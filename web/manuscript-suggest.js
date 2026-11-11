/* Suggest mode: edits kept as tracked insertions and deletions.

   While Suggest is on, what the author types is marked as proposed text
   (`suggest_ins`) and what they delete stays on the page struck through
   (`suggest_del`), each under an id so it can be accepted or rejected on
   its own, with who made it and when. The marks are written into the
   chapter's Markdown as `<!-- atlas:ins id=… by="…" at=… -->…<!-- /atlas:ins -->`
   and `<!-- atlas:del … -->` (tools/atlas-editor/entry.js), so they are
   saved with the chapter.

   Structure is tracked too, as an attribute on the block it belongs to:
   Enter proposes a paragraph break (`<!-- atlas:break ins … -->` on the
   line before the new paragraph), Backspace or Delete across one proposes
   joining the two (`atlas:break del`), and wrapping paragraphs in a list
   proposes the list (`atlas:list ins`). Text typed through an input method
   is marked once the composition ends, so the half-typed word is left to
   the input method while it is being chosen.

   Exports leave every pending suggestion out (the text as written,
   world/manuscript/suggestions.py); Read shows the text as it would be if
   every suggestion were accepted; word counts, Insights and Checks read
   neither side and count proposed words apart, as "suggested". Undo,
   formatting and other structure go through as they are. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptSuggest = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* A transaction that accepts or rejects carries this meta, and is never
     tracked itself. */
  const META = 'atlas-suggest';
  const ID = '[A-Za-z0-9_-]{1,40}';
  const ATTRS = '(?: by="[^"<>\\n]{0,60}")?(?: at=[0-9TZ:.-]{1,24})?';
  const SUGGESTION_RE = new RegExp(`<!-- atlas:(ins|del) id=(${ID})${ATTRS} -->([\\s\\S]*?)<!-- \\/atlas:\\1 -->`, 'g');
  const OPEN_RE = new RegExp(`<!-- atlas:(?:(?:break|list) )?(?:ins|del) id=(${ID})`, 'g');
  const LIST_MARKER = '(?:[-*+]|\\d+[.)])';

  /* A proposed break taken away: the two blocks run together, a layout
     hint for the second one going with it. A pasted list's first item
     runs on into the paragraph before, its list hint going too. */
  const joinRe = kind => new RegExp(`[ \\t]*\\n(?:[ \\t>]*\\n)*(?:[ \\t>]*<!-- atlas:list ${kind} id=${ID}${ATTRS} -->[ \\t]*\\n)?`
    + `[ \\t>]*(?:${LIST_MARKER}[ \\t]+)?<!-- atlas:break ${kind} id=${ID}${ATTRS} -->[ \\t]*\\n`
    + `(?:[ \\t>]*<!-- atlas:layout [^>\\n]*-->[ \\t]*\\n)?[ \\t>]*`, 'g');
  /* An empty paragraph whose break is taken away goes with its hint, the
     blank line around it kept, so the blocks either side stay apart. */
  const emptyRe = kind => new RegExp(`\\n[ \\t>]*(?:${LIST_MARKER}[ \\t]+)?<!-- atlas:break ${kind} id=${ID}${ATTRS} -->[ \\t]*(?=\\n[ \\t>]*\\n|\\n?$)`, 'g');
  /* A block hint dropped, the block it stood on kept. */
  const hintRe = (hint, kind) => new RegExp(`<!-- atlas:${hint} ${kind} id=${ID}${ATTRS} -->[ \\t]*(?:\\n[ \\t>]*|$)`, 'g');
  const listHintRe = kind => new RegExp(`^([ \\t>]*)<!-- atlas:list ${kind} id=${ID}${ATTRS} -->[ \\t]*$`);

  /* The lists after a `kind` list hint, unwrapped into their paragraphs:
     each item's marker goes, its continuation lines come out by the
     marker's width, and items become paragraphs of their own. A list
     right after it (another bullet or delimiter) is left alone. */
  function unwrapLists(markdown, kind) {
    const pattern = listHintRe(kind);
    const lines = markdown.split('\n');
    const out = [];
    for (let index = 0; index < lines.length; index += 1) {
      const hint = pattern.exec(lines[index]);
      if (!hint) {
        out.push(lines[index]);
        continue;
      }
      const prefix = hint[1];
      let width = 0;
      let items = 0;
      let kept = '';
      while (index + 1 < lines.length) {
        const line = lines[index + 1];
        const blank = !line.replace(/[ \t>]/g, '');
        const rest = line.startsWith(prefix) ? line.slice(prefix.length) : null;
        const marker = rest === null ? null : new RegExp(`^${LIST_MARKER}(?:[ \\t]+|$)`).exec(rest);
        // A new bullet or delimiter starts the next list, which stays.
        const sort = marker ? marker[0].trim().slice(-1) : '';
        if (marker && items && sort !== kept) break;
        if (marker) {
          kept = sort;
          if (items && out.length && out[out.length - 1].replace(/[ \t>]/g, '')) out.push(prefix.trimEnd());
          width = marker[0].length;
          out.push(prefix + rest.slice(width));
          items += 1;
        } else if (blank) {
          out.push(line);
        } else if (rest !== null && /^ +/.test(rest) && items) {
          const lead = /^ */.exec(rest)[0].length;
          out.push(prefix + rest.slice(Math.min(lead, width)));
        } else {
          break;
        }
        index += 1;
      }
    }
    return out.join('\n');
  }

  /* The chapter as it reads with every suggestion accepted. */
  function accepted(markdown) {
    const text = String(markdown || '');
    if (!text.includes('<!-- atlas:')) return text;
    // Blocks first: a struck space at a paragraph's edge is inside its
    // marker until the inline pass, so a join never eats it.
    let out = text.replace(emptyRe('del'), '').replace(joinRe('del'), '').replace(hintRe('break', 'ins'), '');
    out = unwrapLists(out, 'del').replace(hintRe('list', 'ins'), '');
    return out.replace(SUGGESTION_RE, (_, kind, _id, body) => (kind === 'ins' ? body : ''));
  }

  /* The chapter as written, every suggestion set aside. */
  function original(markdown) {
    const text = String(markdown || '');
    if (!text.includes('<!-- atlas:')) return text;
    let out = text.replace(emptyRe('ins'), '').replace(joinRe('ins'), '').replace(hintRe('break', 'del'), '');
    out = unwrapLists(out, 'ins').replace(hintRe('list', 'del'), '');
    return out.replace(SUGGESTION_RE, (_, kind, _id, body) => (kind === 'del' ? body : ''));
  }

  /* The words nobody is proposing to change: what word counts, Insights
     and Checks read. Both sides of every pending suggestion are left out
     (block hints are comments, which the counters drop). */
  function settled(markdown) {
    const text = String(markdown || '');
    if (!text.includes('<!-- atlas:')) return text;
    return text.replace(SUGGESTION_RE, '');
  }

  /* The proposed text alone, one passage per insertion, for the
     "suggested" count shown beside the settled one. */
  function suggested(markdown) {
    const text = String(markdown || '');
    if (!text.includes('<!-- atlas:ins')) return '';
    return Array.from(text.matchAll(SUGGESTION_RE)).filter(match => match[1] === 'ins')
      .map(match => match[3]).join('\n\n');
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

  /* Who is suggesting (a name with no quotes or angle brackets, so it
     stays inside its Markdown comment) and the second they did. */
  function cleanName(name) {
    return String(name || '').replace(/["<>\r\n]/g, '').replace(/\s+/g, ' ').trim().slice(0, 60);
  }
  function stamp(options = {}) {
    const at = new Date(options.now ?? Date.now()).toISOString().slice(0, 19) + 'Z';
    return { by: cleanName(options.by), at };
  }

  const types = schema => ({ ins: schema.marks.suggest_ins, del: schema.marks.suggest_del });
  const LISTS = new Set(['bullet_list', 'ordered_list']);
  const canSuggest = node => Boolean(node && node.type.spec.attrs && 'suggest' in node.type.spec.attrs);
  const hasInline = (doc, from, to) => {
    let found = false;
    doc.nodesBetween(from, to, node => {
      if (node.isInline) found = true;
      return !found;
    });
    return found;
  };

  /* The suggestion of `type` touching [from, to), so typing on at the end
     of an insertion, or deleting on from a deletion, extends it: the same
     id, and its author and time when it is the same author's. */
  function neighbourAttrs(doc, from, to, type, who) {
    const before = doc.resolve(from).nodeBefore;
    const after = doc.resolve(to).nodeAfter;
    for (const node of [before, after]) {
      const mark = node && type.isInSet(node.marks);
      if (mark) return mark.attrs.by === who.by ? mark.attrs : { ...who, id: mark.attrs.id };
    }
    return { ...who, id: freshId() };
  }

  /* Removed content as it comes back: struck through, except what was
     itself only proposed, which goes for good. Text already struck keeps
     its own suggestion. */
  function strike(kit, fragment, marks, attrs) {
    const nodes = [];
    fragment.forEach(node => {
      if (node.isInline) {
        if (marks.ins.isInSet(node.marks)) return;
        nodes.push(marks.del.isInSet(node.marks) ? node : node.mark(marks.del.create(attrs).addToSet(node.marks)));
      } else if (node.content.size) {
        nodes.push(node.copy(strike(kit, node.content, marks, attrs)));
      } else {
        nodes.push(node);
      }
    });
    return kit.Fragment.fromArray(nodes);
  }

  /* Give every block that starts inside [from, to) a proposed break
     (`kind`) under `attrs`: the paragraphs a paste brought in, or the
     ones a struck deletion put back. A list a paste brought in is
     proposed whole as well, so rejecting it takes the list away. */
  function markBreaks(out, from, to, kind, attrs) {
    const found = [];
    let listEnd = -1;
    out.doc.nodesBetween(from, to, (node, pos) => {
      if (node.isTextblock) {
        if (pos >= from && pos < to && canSuggest(node) && !node.attrs.suggest) found.push(pos);
        return false;
      }
      if (kind === 'ins' && LISTS.has(node.type.name) && pos >= from && pos + node.nodeSize <= to && pos >= listEnd
          && canSuggest(node) && !node.attrs.suggest && !insideProposedList(out.doc.resolve(pos))) {
        found.push(pos);
        listEnd = pos + node.nodeSize;
      }
      return true;
    });
    for (const pos of found) {
      const node = out.doc.nodeAt(pos);
      out.setNodeMarkup(pos, null, { ...node.attrs, suggest: { kind, ...attrs } });
    }
  }

  /* Inside a list that is itself proposed, a new item is part of that
     proposal, not one of its own. */
  function insideProposedList($pos) {
    for (let depth = $pos.depth; depth > 0; depth -= 1) {
      const node = $pos.node(depth);
      if (LISTS.has(node.type.name) && node.attrs.suggest?.kind === 'ins') return true;
    }
    return false;
  }

  /* A paragraph taken out of a list (Shift+Tab, the list button, Enter on
     an empty last item): the list is split around the items the step
     would lift, and those, as a list of their own, are proposed for
     removal. True when the step was such a lift and is handled. */
  function trackLift(out, step, json, marks, who) {
    const doc = out.doc;
    const $gap = doc.resolve(json.gapFrom);
    let depth = $gap.depth;
    while (depth > 0 && !LISTS.has($gap.node(depth).type.name)) depth -= 1;
    if (!depth || insideProposedList($gap)) return false;
    // Out of a nested list the item stays a list item: not a lift out.
    for (let up = depth - 1; up > 0; up -= 1) if (LISTS.has($gap.node(up).type.name)) return false;
    const list = $gap.node(depth);
    if (!canSuggest(list)) return false;
    const test = step.apply(doc);
    if (test.failed) return false;
    const $after = test.doc.resolve(step.getMap().map(json.gapFrom, 1));
    for (let up = $after.depth; up > 0; up -= 1) if (LISTS.has($after.node(up).type.name)) return false;
    // Already proposed for removal: nothing more to propose.
    if (list.attrs.suggest) return true;
    const first = $gap.index(depth);
    const $end = doc.resolve(json.gapTo);
    const last = $end.depth >= depth && $end.node(depth) === list ? Math.max(first, $end.index(depth)) : first;
    let start = $gap.before(depth) + 1;
    for (let index = 0; index < first; index += 1) start += list.child(index).nodeSize;
    let end = start;
    for (let index = first; index <= last; index += 1) end += list.child(index).nodeSize;
    // Items that are only proposed (Enter twice at a list's end) leave
    // the list as they are: still a proposed paragraph, now after it.
    let proposed = true;
    doc.nodesBetween(start, end, node => {
      if (node.isTextblock) {
        if (node.attrs.suggest?.kind !== 'ins' || (node.content.size && !onlyProposed(node, marks.ins))) proposed = false;
        return false;
      }
      return proposed;
    });
    if (proposed) return false;
    const numbered = typeof list.attrs.order === 'number';
    if (last < list.childCount - 1) {
      out.split(end);
      if (numbered) out.setNodeMarkup(end + 1, null, { ...list.attrs, order: list.attrs.order + last + 1 });
    }
    if (first > 0) out.split(start);
    const pos = first > 0 ? start + 1 : $gap.before(depth);
    const lifted = out.doc.nodeAt(pos);
    out.setNodeMarkup(pos, null, { ...lifted.attrs, ...(numbered ? { order: list.attrs.order + first } : {}),
      suggest: { kind: 'del', ...who, id: freshId() } });
    return true;
  }

  /* One step, already in `out.doc`'s positions, added to `out` as a
     suggestion. Returns the caret it leaves (a position and a side), or
     null to keep the transaction's own. */
  function trackStep(kit, out, step, marks, who, selection) {
    const json = step.toJSON();
    const doc = out.doc;
    const from = json.from ?? 0;
    const to = json.to ?? from;

    if (json.stepType === 'replaceAround') {
      // Paragraphs wrapped in a list: the list is the suggestion.
      const wrapper = step.slice.content.firstChild;
      if (json.gapFrom === from && json.gapTo === to && !step.slice.openStart && !step.slice.openEnd
          && wrapper && LISTS.has(wrapper.type.name) && !out.maybeStep(step).failed) {
        const list = out.doc.nodeAt(from);
        if (canSuggest(list) && !insideProposedList(out.doc.resolve(from))) {
          out.setNodeMarkup(from, null, { ...list.attrs, suggest: { kind: 'ins', ...who, id: freshId() } });
        }
        return null;
      }
      if (!trackLift(out, step, json, marks, who)) out.maybeStep(step);
      return null;
    }
    if (json.stepType !== 'replace') {
      out.maybeStep(step);
      return null;
    }
    const size = step.slice.size;
    const removedText = to > from && hasInline(doc, from, to);
    const insertedText = size > 0 && hasInline(step.slice.content, 0, step.slice.content.size);

    // A paragraph split (Enter): the new block's break is proposed.
    if (to === from && size && !insertedText) {
      if (out.maybeStep(step).failed) return null;
      const $start = out.doc.resolve(Math.min(from + size, out.doc.content.size));
      const block = $start.parent;
      if (block.isTextblock && $start.parentOffset === 0 && canSuggest(block) && !insideProposedList($start)) {
        const attrs = { ...who, id: freshId() };
        out.setNodeMarkup($start.before(), null, { ...block.attrs, suggest: { kind: 'ins', ...attrs } });
        // Markdown keeps no space at a paragraph's edge, so the spaces the
        // break leaves there are struck under the same suggestion: gone
        // when it is accepted, back between the words when it is rejected.
        const edges = [];
        const head = block.firstChild;
        const lead = head && head.isText && !marks.ins.isInSet(head.marks) && !marks.del.isInSet(head.marks)
          ? /^\s+/.exec(head.text) : null;
        if (lead) edges.push([$start.pos, $start.pos + lead[0].length]);
        const $end = out.doc.resolve(from);
        const tail = $end.parent.isTextblock && $end.parentOffset === $end.parent.content.size ? $end.parent.lastChild : null;
        const trail = tail && tail.isText && !marks.ins.isInSet(tail.marks) && !marks.del.isInSet(tail.marks)
          ? /\s+$/.exec(tail.text) : null;
        if (trail) edges.push([from - trail[0].length, from]);
        for (const [start, end] of edges) out.addMark(start, end, marks.del.create(attrs));
      }
      return null;
    }

    // Two blocks joined (Backspace at a paragraph's start, Delete at its
    // end): the join is proposed, and the blocks stay apart.
    if (to > from && !size && !removedText) {
      const $from = doc.resolve(from);
      const $to = doc.resolve(to);
      const joining = $from.parent.isTextblock && $to.parent.isTextblock && $to.parentOffset === 0
        && $from.parentOffset === $from.parent.content.size && $from.parent !== $to.parent;
      if (!joining || !canSuggest($to.parent) || $to.parent.attrs.suggest?.kind === 'ins') {
        // Taking away a break that was only proposed, or an empty block.
        out.maybeStep(step);
        return null;
      }
      if (!$to.parent.attrs.suggest) {
        out.setNodeMarkup($to.before(), null, { ...$to.parent.attrs, suggest: { kind: 'del', ...who, id: freshId() } });
      }
      // Backspace goes on into the paragraph before; Delete into the next.
      const backspace = selection.empty && selection.head >= to;
      return backspace ? { pos: from, bias: -1, index: out.steps.length } : { pos: to, bias: 1, index: out.steps.length };
    }

    // A plain replacement: typing, deleting, pasting, cutting, a drop.
    const main = out.steps.length;
    if (out.maybeStep(step).failed) return null;
    if (size) {
      const attrs = neighbourAttrs(out.doc, from, from + size, marks.ins, who);
      out.addMark(from, from + size, marks.ins.create(attrs));
      markBreaks(out, from, from + size, 'ins', attrs);
    }
    if (to > from) {
      const removed = doc.slice(from, to);
      const attrs = neighbourAttrs(doc, from, to, marks.del, who);
      const content = strike(kit, removed.content, marks, attrs);
      if (content.size || removed.openStart || removed.openEnd) {
        const before = out.doc.content.size;
        out.replace(from, from, new kit.Slice(content, removed.openStart, removed.openEnd));
        // The paragraph breaks the struck text crossed are proposed for
        // removal with it.
        markBreaks(out, from, from + (out.doc.content.size - before), 'del', attrs);
      }
    }
    // Backspace leaves the caret before what it struck, so the next one
    // strikes the letter before; Delete and typing leave it after.
    const backspace = !size && selection.empty && selection.head === to && to > from;
    const after = out.mapping.slice(main + 1).map(from + size, backspace ? -1 : 1);
    return { pos: after, bias: backspace ? -1 : 1, index: out.steps.length };
  }

  /* `tr`, made on `state`, as a suggestion: the same edits, with what they
     inserted marked as proposed and what they removed put back struck
     through. Steps are taken in order, each mapped past what the earlier
     ones put back. Undo, an accept or reject, and an edit that keeps no
     history come back unchanged. */
  function track(kit, tr, state, options = {}) {
    const marks = types(state.schema);
    if (!marks.ins || !marks.del || !tr.docChanged || tr.getMeta(META) || tr.getMeta('history$')
        || tr.getMeta('addToHistory') === false) return tr;
    const who = stamp(options);
    const out = state.tr;
    // Positions in tr's document as it stood before step i, mapped into out's.
    let toOut = new kit.Mapping();
    let caret = null;
    for (let index = 0; index < tr.steps.length; index += 1) {
      const step = tr.steps[index];
      const mapped = index === 0 ? step : step.map(toOut);
      if (!mapped) continue;
      const start = out.steps.length;
      const selection = index === 0 ? state.selection : { empty: true, head: -1 };
      const left = trackStep(kit, out, mapped, marks, who, selection);
      if (left) caret = left;
      else if (out.steps.length > start) caret = null;
      const next = new kit.Mapping();
      next.appendMap(step.getMap().invert());
      next.appendMapping(toOut);
      // The step itself, when it went in as it was, mirrors its inverse.
      for (let added = start; added < out.steps.length; added += 1) {
        next.appendMap(out.steps[added].getMap(), added === start && out.steps[added] === mapped ? 0 : undefined);
      }
      toOut = next;
    }
    if (!out.docChanged && !caret) return out;
    let head;
    let bias = 1;
    if (caret) {
      head = out.mapping.slice(caret.index).map(caret.pos, caret.bias);
      bias = caret.bias;
    } else {
      head = toOut.map(tr.selection.head, 1);
    }
    out.setSelection(kit.Selection.near(out.doc.resolve(Math.max(0, Math.min(head, out.doc.content.size))), bias));
    if (tr.scrolledIntoView) out.scrollIntoView();
    for (const key of ['uiEvent', 'paste', 'pointer']) {
      const value = tr.getMeta(key);
      if (value !== undefined) out.setMeta(key, value);
    }
    if (tr.storedMarksSet) out.setStoredMarks(tr.storedMarks);
    return out;
  }

  /* After an input method's composition: the text it wrote between `base`
     (the document as it stood when the composition began) and `state`,
     made a suggestion as if it had been typed in one go. Null when the
     composition changed nothing. */
  function trackComposition(kit, base, state, options = {}) {
    const start = base.content.findDiffStart(state.doc.content);
    if (start == null) return null;
    let { a: endA, b: endB } = base.content.findDiffEnd(state.doc.content);
    const overlap = start - Math.min(endA, endB);
    if (overlap > 0) {
      endA += overlap;
      endB += overlap;
    }
    const before = kit.EditorState.create({ doc: base });
    const typed = before.tr.replace(start, endA, state.doc.slice(start, endB));
    const tracked = track(kit, typed, before, options);
    if (tracked === typed) return null;
    const goal = tracked.doc;
    const from = state.doc.content.findDiffStart(goal.content);
    if (from == null) return null;
    const ends = state.doc.content.findDiffEnd(goal.content);
    let { a: toA, b: toB } = ends;
    const lap = from - Math.min(toA, toB);
    if (lap > 0) {
      toA += lap;
      toB += lap;
    }
    const tr = state.tr.replace(from, toA, goal.slice(from, toB)).setMeta(META, true);
    const head = Math.min(tracked.selection.head, tr.doc.content.size);
    tr.setSelection(kit.Selection.near(tr.doc.resolve(head)));
    return tr;
  }

  /* Every suggestion in document order: its id, its kind ('ins' or
     'del'), its shape ('text', 'break' or 'list'), where it lies, what it
     says and who made it when. A break's or a list's `from` is where the
     caret goes to show it; `pos` is the block itself. */
  function ranges(doc) {
    const rows = [];
    let last = null;
    doc.descendants((node, pos) => {
      if (!node.isInline) {
        const suggest = node.attrs.suggest;
        if (suggest && suggest.id) {
          const inside = node.isTextblock ? pos + 1 : Math.min(pos + 3, pos + node.nodeSize - 1);
          rows.push({ id: suggest.id, kind: suggest.kind === 'del' ? 'del' : 'ins', type: node.isTextblock ? 'break' : 'list',
            pos, from: inside, to: inside, text: '', by: suggest.by || '', at: suggest.at || '' });
          last = null;
        }
        return true;
      }
      const mark = node.marks.find(item => item.type.name === 'suggest_ins' || item.type.name === 'suggest_del');
      if (!mark) return false;
      const kind = mark.type.name === 'suggest_ins' ? 'ins' : 'del';
      if (last && last.id === mark.attrs.id && last.kind === kind && last.to === pos) {
        last.to = pos + node.nodeSize;
        last.text += node.text || '';
      } else {
        last = { id: mark.attrs.id, kind, type: 'text', pos, from: pos, to: pos + node.nodeSize, text: node.text || '',
          by: mark.attrs.by || '', at: mark.attrs.at || '' };
        rows.push(last);
      }
      return false;
    });
    return rows;
  }

  /* The block at `pos` joined to the one before it: up through the blocks
     it opens (a new list item's paragraph joins its item to the item
     before), then one structural join. False when nothing is there to
     join to. */
  function joinBefore(kit, tr, pos) {
    let $pos = tr.doc.resolve(pos);
    let depth = 1;
    while ($pos.index() === 0 && $pos.depth > 0) {
      pos = $pos.before();
      $pos = tr.doc.resolve(pos);
      depth += 1;
    }
    if ($pos.index() === 0) return false;
    const step = kit.Step.fromJSON(tr.doc.type.schema, { stepType: 'replace', from: pos - depth, to: pos + depth, structure: true });
    return !tr.maybeStep(step).failed;
  }

  /* The list at `pos` replaced by its items' own blocks. */
  function unwrapList(kit, tr, pos) {
    const list = tr.doc.nodeAt(pos);
    const blocks = [];
    list.forEach(item => item.forEach(child => blocks.push(child)));
    tr.replaceWith(pos, pos + list.nodeSize, kit.Fragment.fromArray(blocks));
  }

  /* A transaction accepting (or rejecting) the suggestions `ids`, or all
     of them when `ids` is null. Accepting an insertion keeps it and a
     deletion carries it out; rejecting does the opposite. Taken from the
     end, so every earlier position still holds. */
  function resolve(state, ids, accept, kit = globalThis.AtlasEditorKit) {
    const marks = types(state.schema);
    const tr = state.tr.setMeta(META, true);
    if (!marks.ins) return tr;
    let rows = ranges(state.doc).filter(row => !ids || ids.includes(row.id));
    // A proposed list holding nothing but proposed text (a paste) goes
    // whole when it is rejected, everything proposed inside it with it;
    // first, so a paragraph after it joins the one before.
    if (!accept && kit) {
      const gone = rows.filter(row => row.type === 'list' && row.kind === 'ins'
        && onlyProposed(state.doc.nodeAt(row.pos), marks.ins));
      for (const row of gone) {
        const size = state.doc.nodeAt(row.pos).nodeSize;
        rows = rows.filter(other => other === row || other.pos <= row.pos || other.pos >= row.pos + size);
      }
      for (const row of gone.reverse()) {
        tr.delete(tr.mapping.map(row.pos), tr.mapping.map(row.pos + state.doc.nodeAt(row.pos).nodeSize));
      }
      rows = rows.filter(row => !gone.includes(row));
    }
    rows.sort((a, b) => b.pos - a.pos || b.from - a.from);
    const map = pos => tr.mapping.map(pos);
    for (const row of rows) {
      const keep = (row.kind === 'ins') === accept;
      if (row.type === 'text') {
        if (keep) tr.removeMark(map(row.from), map(row.to), marks[row.kind]);
        else tr.delete(map(row.from), map(row.to));
        continue;
      }
      const pos = map(row.pos);
      const node = tr.doc.nodeAt(pos);
      if (!node || !node.attrs.suggest) continue;
      const cleared = () => tr.setNodeMarkup(pos, null, { ...node.attrs, suggest: null });
      if (keep || !kit) {
        cleared();
        // A list kept after it was proposed out of one joins the lists
        // either side of it again.
        if (kit && row.type === 'list' && row.kind === 'del') rejoinList(tr, pos);
      } else if (row.type === 'list') unwrapList(kit, tr, pos);
      else if (!joinBefore(kit, tr, pos)) cleared();
    }
    return tr;
  }

  /* Whether every inline node in `node` is proposed text. */
  function onlyProposed(node, type) {
    let inline = 0;
    let proposed = true;
    node?.descendants(child => {
      if (!child.isInline) return proposed;
      inline += 1;
      if (!type.isInSet(child.marks)) proposed = false;
      return false;
    });
    return Boolean(node) && inline > 0 && proposed;
  }

  /* The list at `pos` joined to a list of its kind right after it and
     right before it. */
  function rejoinList(tr, pos) {
    const node = tr.doc.nodeAt(pos);
    const end = pos + node.nodeSize;
    const after = tr.doc.resolve(end).nodeAfter;
    if (after && after.type === node.type && !after.attrs.suggest) tr.join(end);
    const before = tr.doc.resolve(pos).nodeBefore;
    if (before && before.type === node.type && !before.attrs.suggest) tr.join(pos);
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

  return Object.freeze({
    META, accepted, original, settled, suggested, count, stamp, cleanName,
    track, trackComposition, ranges, resolve, near,
  });
}));
