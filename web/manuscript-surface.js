/* Manuscript surface: the writing area and everything that edits it.

   ProseMirror from the vendored editor kit when it loaded, with the
   Markdown round trip owned by the kit's schema; otherwise the plain
   textarea, which is also what the DOM-free tests drive. Typing `[[`
   offers vault pages; the Insert dialog places maps and links; a click on
   a wiki link opens its page in the world panel. Every text change ends in
   the controller's handleTextChange. */
(function attachAtlasManuscriptSurface(root, factory) {
  const isNode = typeof module === 'object' && module.exports;
  const text = isNode ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const design = isNode ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const prose = isNode ? require('./prose-analysis.js') : root.AtlasProseAnalysis;
  const suggest = isNode ? require('./manuscript-suggest.js') : root.AtlasManuscriptSuggest;
  const api = factory(text, design, prose, suggest);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptSurface = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptSurfaceModule(Text, Design, Prose, Suggest) {
  'use strict';

  const { chapterOutline, linkQueryBefore, filterLinkTargets, linkTargetName, isFigurePath, figureSrc, LEAF,
          LINK_CLOSE_RE } = Text;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(ctx) {
    const { view, linkMenu, editor, ids, hub, deps, el, listen, panes } = ctx;
    const { document, escapeHtml, announceInteraction, requestConfirmation, editorKit,
            schedule, cancel } = deps;
    // How long the lenses wait after the last edit before they redraw. Until
    // then the marks already on screen are carried along with the text, so
    // typing never pays for a pass over the whole chapter.
    const LENS_SETTLE_MS = 200;
    const allPanes = () => Object.values(panes);
    const isActive = pane => ctx.activePane() === pane;
    /* A drag from one pane into the other. ProseMirror treats a drop from
       a different editor as a paste, so the words would be in both chapters
       until the author deleted them by hand; the source pane watches for
       its drag landing in the other pane and removes what was dragged. */
    let dragExchange = null;

    /* "Insertion, suggested by Ann, 11 Nov 2026, 14:30:15": what a suggestion
       is, who made it and when, for its hover tip. */
    const sayHere = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const SUGGESTION_KINDS = {
      text: { ins: 'Insertion', del: 'Deletion' },
      break: { ins: 'New paragraph', del: 'Paragraphs joined' },
      list: { ins: 'New list', del: 'List removed' },
    };
    function suggestionTip(kind, type, attrs) {
      const what = sayHere(SUGGESTION_KINDS[type]?.[kind] || 'Suggestion');
      const when = attrs?.at ? new Date(attrs.at) : null;
      const time = when && !Number.isNaN(when.getTime())
        ? when.toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.(), { dateStyle: 'medium', timeStyle: 'medium' }) : '';
      if (attrs?.by && time) return sayHere('{what}, suggested by {name}, {time}', { what, name: attrs.by, time });
      if (attrs?.by) return sayHere('{what}, suggested by {name}', { what, name: attrs.by });
      if (time) return sayHere('{what}, suggested {time}', { what, time });
      return what;
    }

    const handleTextChange = (...args) => hub.handleTextChange(...args);
    const onInput = (...args) => hub.onInput(...args);
    const flush = (...args) => hub.flush(...args);
    const openLinkTarget = (...args) => hub.openLinkTarget(...args);
    const loadLinkTargets = (...args) => hub.loadLinkTargets(...args);
    const loadGazetteer = (...args) => hub.loadGazetteer?.(...args);
    const currentStyle = (...args) => hub.currentStyle(...args);
    const writeDraft = (...args) => hub.writeDraft(...args);
    const setStatus = (...args) => hub.setStatus(...args);
    const render = (...args) => hub.render(...args);
    const scheduleAutosave = (...args) => hub.scheduleAutosave(...args);

    // ------------------------------------------------------------------
    // Writing surface: ProseMirror when the kit loaded, else the textarea
    // ------------------------------------------------------------------

    function createTextareaSurface(textarea) {
      return {
        kind: 'textarea',
        getText: () => String(textarea?.value ?? ''),
        setText(text) { if (textarea && textarea.value !== text) textarea.value = text; },
        setReadOnly(flag) { if (textarea) textarea.readOnly = Boolean(flag); },
        focus() { textarea?.focus?.(); },
        insertText(text) {
          if (!textarea) return;
          const start = Number(textarea.selectionStart ?? textarea.value.length);
          const end = Number(textarea.selectionEnd ?? start);
          textarea.value = textarea.value.slice(0, start) + text + textarea.value.slice(end);
          textarea.selectionStart = textarea.selectionEnd = start + text.length;
          onInput({ target: textarea });
        },
        insertLink(title) {
          if (!textarea) return;
          const start = Number(textarea.selectionStart ?? textarea.value.length);
          const end = Number(textarea.selectionEnd ?? start);
          const before = textarea.value.slice(Math.max(0, start - 1), start);
          const after = textarea.value.slice(end, end + 1);
          const prefix = before && !/\s/.test(before) ? ' ' : '';
          const suffix = after && !/[\s.,!?;:]/.test(after) ? ' ' : '';
          this.insertText(`${prefix}[[${title}]]${suffix}`);
        },
        insertSceneBreak(id) { this.insertText(`\n\n<!-- atlas:scene id=${id} -->\n\n`); },
        currentSceneIndex() {
          if (!textarea) return 0;
          const at = Number(textarea.selectionStart ?? textarea.value.length);
          const scenes = Text.chapterScenes(textarea.value);
          const index = scenes.findIndex(scene => at >= scene.start && at < scene.end);
          return index < 0 ? Math.max(0, scenes.length - 1) : index;
        },
        goToScene(index) {
          if (!textarea) return false;
          const scene = Text.chapterScenes(textarea.value)[index];
          if (!scene) return false;
          textarea.selectionStart = textarea.selectionEnd = scene.start;
          textarea.focus?.();
          return true;
        },
        refreshScenes() {},
        selectionText() { return String(textarea?.value || '').slice(textarea?.selectionStart || 0, textarea?.selectionEnd || 0); },
        replaceSelection(value) { this.insertText(value); },
        prepareCut() {
          const before = this.getText();
          const from = textarea?.selectionStart || 0, to = textarea?.selectionEnd || 0;
          if (from === to) return null;
          return { before, markdown: before.slice(0, from) + before.slice(to), excerpt: before.slice(from, to) };
        },
        prepareInsertMarkdown(value) {
          const before = this.getText();
          const at = textarea?.selectionEnd ?? before.length;
          return { before, markdown: before.slice(0, at) + value + before.slice(at) };
        },
        insertPlaceholder() {
          if (!textarea) return;
          const at = textarea.selectionEnd ?? textarea.value.length;
          textarea.selectionStart = textarea.selectionEnd = at;
          this.insertText('[TODO: detail]');
          textarea.selectionStart = at;
        },
        findNext(pattern, { fromStart = false, proseOnly = false } = {}) {
          if (!textarea) return null;
          const after = fromStart ? 0 : textarea.selectionEnd || 0;
          pattern.lastIndex = 0;
          let first = null, found = null, hit;
          while ((hit = pattern.exec(textarea.value))) {
            if (!hit[0]) { pattern.lastIndex += 1; continue; }
            if (proseOnly && !(hub.placeholderRows?.(textarea.value) || []).some(row => row.offset === hit.index)) continue;
            const row = { from: hit.index, to: hit.index + hit[0].length, text: hit[0] };
            first ||= row;
            if (row.from >= after) { found = row; break; }
          }
          const row = found || first;
          if (row) { textarea.selectionStart = row.from; textarea.selectionEnd = row.to; textarea.focus?.(); }
          return row;
        },
        addNote() { return false; },
        noteRanges() { return []; },
        removeNote() { return false; },
        selectNote() { return false; },
        goToHeading(index) {
          if (!textarea) return false;
          const outline = chapterOutline(textarea.value);
          const row = outline[index];
          if (!row) return false;
          const lines = textarea.value.split(/\r?\n/);
          const start = lines.slice(0, row.line - 1).reduce((sum, line) => sum + line.length + 1, 0);
          textarea.selectionStart = start;
          textarea.selectionEnd = start + lines[row.line - 1].length;
          textarea.focus?.();
          return true;
        },
        destroy() {},
      };
    }

    function textBeforeCursor(editorState) {
      const $from = editorState.selection.$from;
      return $from.parent.textBetween(0, $from.parentOffset, undefined, LEAF);
    }

    function createProseMirrorSurface(mount, textarea, pane) {
      const kit = editorKit;
      const { schema } = kit;
      let readOnly = false;
      let text = '';
      let editorView = null;

      /* Pasted or dropped text carrying a scene marker the chapter already
         has (a passage moved in from the other pane, or the same passage
         twice) gets a fresh id for the repeat, so the chapter never names
         one scene twice. A drag within this pane that moves rather than
         copies is left alone: its marker is leaving as it arrives. */
      function renumberPastedScenes(slice) {
        const type = schema.nodes.scene_break;
        if (!type || !editorView || editorView.dragging?.move) return slice;
        const taken = new Set();
        editorView.state.doc.descendants(node => {
          if (node.type === type) taken.add(node.attrs.id);
          return !node.isTextblock;
        });
        for (const row of pane.slot.chapter?.scenes || []) taken.add(row.id);
        const fresh = Text.sceneIdAllocator(taken);
        let changed = false;
        const walk = fragment => {
          const nodes = [];
          fragment.forEach(node => {
            if (node.type === type) {
              if (taken.has(node.attrs.id)) {
                nodes.push(type.create({ ...node.attrs, id: fresh() }));
                changed = true;
              } else {
                taken.add(node.attrs.id);
                nodes.push(node);
              }
            } else if (node.content.size) {
              nodes.push(node.copy(walk(node.content)));
            } else {
              nodes.push(node);
            }
          });
          return kit.Fragment.fromArray(nodes);
        };
        const content = walk(slice.content);
        return changed ? new kit.Slice(content, slice.openStart, slice.openEnd) : slice;
      }

      const exchangePlugin = new kit.Plugin({
        props: {
          transformPasted: slice => renumberPastedScenes(slice),
          handleDOMEvents: {
            dragstart(_view, event) {
              dragExchange = { source: pane, move: !(event.altKey || event.ctrlKey), dropped: false };
              return false;
            },
            drop(viewRef, _event) {
              if (dragExchange && dragExchange.source !== pane && viewRef.editable) dragExchange.dropped = true;
              return false;
            },
            dragend(viewRef) {
              const exchange = dragExchange;
              dragExchange = null;
              if (exchange && exchange.source === pane && exchange.dropped && exchange.move) {
                viewRef.dispatch(viewRef.state.tr.deleteSelection().scrollIntoView());
              }
              return false;
            },
          },
        },
      });

      /* Word's rule, not ProseMirror's: a selection becomes bold unless all
         of it already is. Toggling a paragraph that holds one bold letter
         therefore bolds the paragraph rather than un-bolding the letter. */
      function toggleMarkLikeWord(markType) {
        return (editorState, dispatch) => {
          const { from, to, empty } = editorState.selection;
          if (empty) return kit.toggleMark(markType)(editorState, dispatch);
          let hasText = false;
          let allMarked = true;
          editorState.doc.nodesBetween(from, to, node => {
            if (!node.isText) return;
            hasText = true;
            if (!markType.isInSet(node.marks)) allMarked = false;
          });
          if (!hasText) return kit.toggleMark(markType)(editorState, dispatch);
          if (dispatch) {
            const tr = allMarked
              ? editorState.tr.removeMark(from, to, markType)
              : editorState.tr.addMark(from, to, markType.create());
            dispatch(tr.scrollIntoView());
          }
          return true;
        };
      }

      /* Typed quotes become the book language's own: “…” in English and
         Portuguese, „…“ in German, „…” in Polish, «…» in Spanish and
         French; an apostrophe after a letter is always ’. Backspace right
         after one gives the straight mark back (undoInputRule). */
      const QUOTES = {
        en: ['“', '”', '‘'], pt: ['“', '”', '‘'], de: ['„', '“', '‚'],
        pl: ['„', '”', ''], es: ['«', '»', ''], fr: ['«\u00a0', '\u00a0»', ''],
      };
      function quotes() {
        const language = text.bookLanguage?.(currentStyle?.() || {},
          globalThis.AtlasInterfaceLanguage?.language?.()) || 'en';
        return QUOTES[language] || QUOTES.en;
      }
      function quoteRule(pattern, pick) {
        return new kit.InputRule(pattern, (editorState, match, start, end) => {
          // A name typed inside an open [[link is a search for a page, not prose.
          const $from = editorState.doc.resolve(start);
          const before = $from.parent.textBetween(0, $from.parentOffset, undefined, LEAF);
          if (before.lastIndexOf('[[') > before.lastIndexOf(']]')) return null;
          const mark = pick();
          if (!mark) return null;
          return editorState.tr.insertText(mark, start + match[0].length - 1, end);
        });
      }

      function buildInputRules() {
        const opens = /(?:^|[\s{[(<'"‘“„«‚])/.source;
        const rules = [
          quoteRule(new RegExp(`${opens}"$`), () => quotes()[0]),
          quoteRule(/"$/, () => quotes()[1]),
          quoteRule(/[\p{L}\p{N}.,!?;:]'$/u, () => '’'),
          quoteRule(new RegExp(`${opens}'$`), () => quotes()[2]),
          kit.textblockTypeInputRule(/^(#{1,6})\s$/, schema.nodes.heading,
            match => ({ level: match[1].length })),
          kit.wrappingInputRule(/^\s*>\s$/, schema.nodes.blockquote),
          kit.wrappingInputRule(/^\s*([-+*])\s$/, schema.nodes.bullet_list),
          kit.wrappingInputRule(/^(\d+)\.\s$/, schema.nodes.ordered_list,
            match => ({ order: Number(match[1]) }),
            (match, node) => node.childCount + node.attrs.order === Number(match[1])),
          new kit.InputRule(/^(?:---|\*\*\*|\* \* \*)$/, (editorState, match, start, end) =>
            editorState.tr.replaceRangeWith(start, end, schema.nodes.horizontal_rule.create())),
        ];
        return kit.inputRules({ rules });
      }

      function buildKeymap() {
        return kit.keymap({
          'Mod-z': kit.undo,
          'Shift-Mod-z': kit.redo,
          'Mod-y': kit.redo,
          'Mod-b': toggleMarkLikeWord(schema.marks.strong),
          'Mod-i': toggleMarkLikeWord(schema.marks.em),
          'Mod-s': () => { flush(); return true; },
          // A curled quote taken back gives the straight mark typed.
          Backspace: kit.undoInputRule,
          Escape: () => {
            if (linkMenu.open) { closeLinkMenu(); return true; }
            return false;
          },
          Enter: kit.chainCommands(kit.splitListItem(schema.nodes.list_item), kit.baseKeymap.Enter),
          Tab: kit.sinkListItem(schema.nodes.list_item),
          'Shift-Tab': kit.liftListItem(schema.nodes.list_item),
        });
      }

      /* Completion menu keys, the `]]` that closes a hand-typed link, and a
         click on a link opening its page. */
      const linkPlugin = new kit.Plugin({
        props: {
          handleKeyDown(editorViewRef, event) {
            if (!linkMenu.open) return false;
            const key = String(event.key || '');
            if (key === 'ArrowDown') { moveLinkMenu(1); event.preventDefault?.(); return true; }
            if (key === 'ArrowUp') { moveLinkMenu(-1); event.preventDefault?.(); return true; }
            if (key === 'Enter' || key === 'Tab') {
              if (linkMenu.items[linkMenu.index]) {
                acceptLinkItem(linkMenu.items[linkMenu.index]);
                event.preventDefault?.();
                return true;
              }
              return false;
            }
            if (key === 'Escape') { closeLinkMenu(); event.preventDefault?.(); return true; }
            return false;
          },
          handleTextInput(editorViewRef, from, to, typed) {
            if (typed !== ']') return false;
            const $from = editorViewRef.state.doc.resolve(from);
            const before = $from.parent.textBetween(0, $from.parentOffset, undefined, LEAF);
            const match = LINK_CLOSE_RE.exec(before);
            if (!match) return false;
            const split = kit.splitWikilink(match[1]);
            if (!split.target) return false;
            const start = from - match[0].length;
            const tr = editorViewRef.state.tr.replaceRangeWith(
              start, to, kit.wikilinkNode(split.target, split.alias));
            editorViewRef.dispatch(tr.setSelection(kit.TextSelection.create(tr.doc, start + 1)));
            closeLinkMenu();
            return true;
          },
          handleClickOn(editorViewRef, pos, node) {
            if (node?.type?.name !== 'wikilink') return false;
            openLinkTarget(node.attrs.target, { reveal: true });
            return true;
          },
        },
      });

      /* Lenses: sentence rhythm, dialogue, overused words and tags as
         decorations over the prose, rebuilt on every change while any lens
         is on. Paragraph text is read with a leaf stand-in so offsets map
         one-to-one onto document positions.

         A mark's hover text is its data-tip, never a title: ui-hints.js turns
         every title into a data-tip, ProseMirror redraws a decoration whose
         attributes someone else changed, and the redrawn span has its title
         back, so a titled decoration was rewritten hundreds of times a
         second while the author sat still, each round a scan of the page. */
      const lensKey = new kit.PluginKey('atlas-lenses');
      function lensDecorations(doc) {
        const flags = hub.lensFlags ? hub.lensFlags() : null;
        const rows = [];
        /* Dimming is its own choice (off, soft or strong; Lenses menu), not
           part of Focus, and it waits for the caret: until the writer is in
           the page there is no paragraph in hand, so nothing is dimmed. */
        if (hub.dimActive?.() && editorView?.hasFocus?.()) {
          const head = editorView.state.selection.head;
          doc.descendants((node, pos) => {
            if (!node.isTextblock) return true;
            if (!(head >= pos && head <= pos + node.nodeSize)) rows.push(kit.Decoration.node(pos, pos + node.nodeSize, { class: 'ms-dim' }));
            return false;
          });
        }
        if (!flags || !Object.values(flags).some(Boolean)) return kit.DecorationSet.create(doc, rows);
        const context = hub.lensContext ? hub.lensContext(pane) : { watch: new Set(), dialogue: 'double' };
        let state = { carry: false };
        doc.descendants((node, pos) => {
          if (!node.isTextblock) return true;
          if (node.type.name === 'heading') return false;
          const paragraph = node.textBetween(0, node.content.size, '', LEAF);
          const base = pos + 1;
          const para = Prose.analyzeParagraph(paragraph, state, { dialogue: context.dialogue });
          state = { carry: para.carry };
          if (flags.rhythm) for (const sentence of para.sentences) {
            rows.push(kit.Decoration.inline(base + sentence.from, base + sentence.to, { class: `ms-lens-rhythm ms-tier-${sentence.tier}`, 'data-tip': t('{count} words', { count: sentence.words }) }));
          }
          if (flags.dialogue) for (const span of para.dialogue) rows.push(kit.Decoration.inline(base + span.from, base + span.to, { class: 'ms-lens-dialogue' }));
          /* The rate in Insights says how much; this says where. A passive
             naming its agent is a choice, so it is marked more quietly than
             one that leaves the actor out. */
          if (flags.passive) for (const span of para.passive) {
            rows.push(kit.Decoration.inline(base + span.from, base + span.to, {
              class: span.agent ? 'ms-lens-passive has-agent' : 'ms-lens-passive',
              'data-tip': span.agent
                ? t('Passive: {phrase} — names who acted', { phrase: `${span.be} ${span.participle}` })
                : t('Passive: {phrase} — does not say who acted', { phrase: `${span.be} ${span.participle}` }),
            }));
          }
          if (flags.overused && context.watch.size) for (const word of para.words) {
            if (context.watch.has(word.text.toLowerCase())) rows.push(kit.Decoration.inline(base + word.from, base + word.to, { class: 'ms-lens-overused', 'data-tip': t('Reused often in this chapter') }));
          }
          /* Scrivener's linguistic focus on adverbs: the words Insights
             counts in the book's language, shown where they stand so each
             can be weighed; none in a language it has no pattern for. */
          if (flags.adverbs && context.adverbs !== '') for (const word of para.words) {
            if (Prose.isAdverb(word.text, context.adverbs || 'en')) rows.push(kit.Decoration.inline(base + word.from, base + word.to, { class: 'ms-lens-adverb', 'data-tip': t('Adverb') }));
          }
          /* Parts of speech: nouns, verbs, describing words and adverbs
             each in their own tint (English; prose-analysis.js tags them).
             With the Adverbs lens on too, the adverbs keep that lens's mark. */
          if (flags.speech) {
            const kinds = Prose.partsOfSpeech(para.words, paragraph);
            const tips = { noun: t('Noun'), verb: t('Verb'), adjective: t('Adjective'), adverb: t('Adverb') };
            para.words.forEach((word, index) => {
              const kind = kinds[index];
              if (!kind || (kind === 'adverb' && flags.adverbs)) return;
              rows.push(kit.Decoration.inline(base + word.from, base + word.to, { class: `ms-pos-${kind}`, 'data-tip': tips[kind] }));
            });
          }
          if (flags.mentions && context.mentions) {
            const { re, kinds } = context.mentions;
            re.lastIndex = 0;
            let hit;
            while ((hit = re.exec(paragraph))) {
              rows.push(kit.Decoration.inline(base + hit.index, base + hit.index + hit[0].length,
                { class: 'ms-mention', 'data-tip': t('{kind} · Ctrl/Cmd-click to open, right-click for more', { kind: kinds.get(hit[0]) || t('World') }) }, { mention: hit[0] }));
            }
          }
          if (flags.tags) for (const tag of para.tags) {
            const region = tag.side === 'after' ? [tag.span.to, Math.min(paragraph.length, tag.span.to + 80)] : [Math.max(0, tag.span.from - 80), tag.span.from];
            const slice = paragraph.slice(region[0], region[1]);
            const match = new RegExp(`(?<![\\p{L}])${tag.form}(?![\\p{L}])`, 'iu').exec(slice);
            if (match) {
              const plain = tag.base === 'say' || tag.base === 'ask';
              rows.push(kit.Decoration.inline(base + region[0] + match.index, base + region[0] + match.index + match[0].length,
                { class: plain ? 'ms-lens-tag-plain' : 'ms-lens-tag', 'data-tip': plain ? t('Dialogue tag') : t('Dialogue tag other than said or asked') }));
            }
          }
          return false;
        });
        return kit.DecorationSet.create(doc, rows);
      }
      /* Redrawing the lenses reads every paragraph of the chapter, which is
         far too much to do between two keystrokes. An edit therefore carries
         the existing marks along with the text it moved, and the real pass
         waits for the author to pause. */
      let lensTimer = null;
      function scheduleLensRebuild() {
        if (lensTimer) cancel(lensTimer);
        lensTimer = schedule(() => {
          lensTimer = null;
          if (editorView) editorView.dispatch(editorView.state.tr.setMeta(lensKey, true));
        }, LENS_SETTLE_MS);
      }
      /* A mention's own menu (G-4): right-click it, or put the caret in it and
         press the context-menu key or Shift+F10. Cmd-click still goes
         straight to the dossier. Every action is one the World panel and the
         book search already own; the menu only gathers them where the name is. */
      let mentionMenuNode = null;
      function closeMentionMenu(restore = true) {
        if (!mentionMenuNode) return;
        mentionMenuNode.remove();
        mentionMenuNode = null;
        document.removeEventListener('mousedown', dismissMentionMenu, true);
        if (restore) editorView?.focus?.();
      }
      function dismissMentionMenu(event) {
        if (mentionMenuNode && !mentionMenuNode.contains(event.target)) closeMentionMenu(false);
      }
      function mentionAt(editorState, pos) {
        const found = lensKey.getState(editorState).find(pos, pos).find(row => row.spec && row.spec.mention);
        return found ? { name: found.spec.mention, from: found.from, to: found.to } : null;
      }
      function mentionActions(editorViewRef, mention) {
        // The lens redraws 200 ms after an edit and carries its marks along
        // until then, so look either side of the range as well as inside it.
        const doc = editorViewRef.state.doc;
        const around = doc.textBetween(Math.max(0, mention.from - 2), Math.min(doc.content.size, mention.to + 2));
        const actions = [
          ['open', 'Open its dossier', () => openLinkTarget(mention.name, { reveal: true })],
          ['find', 'Find every mention in the book', () => {
            const scope = document.getElementById('manuscript-find-scope');
            if (scope) scope.value = 'book';
            hub.setSideTab('search');
            hub.searchBook(mention.name);
          }],
        ];
        // Already written as [[Name]]: there is nothing to turn into a link.
        if (!around.includes(`[[${mention.name}]]`)) actions.push(['link', 'Make it a link', () => {
          editorViewRef.dispatch(editorViewRef.state.tr.insertText(`[[${mention.name}]]`, mention.from, mention.to));
        }]);
        return actions;
      }
      /* A selected name or placeholder (one to three capitalised words, or
         TK) right-clicked: the menu offers names in its place from the
         world's tongues. Any other right-click keeps the browser's menu. */
      const NAME_LIKE = /^(?:TK|XX+|\p{Lu}[\p{L}'’-]*(?:\s+\p{Lu}[\p{L}'’-]*){0,2})$/u;
      function openNameMenu(editorViewRef, at, event) {
        const { from, to, empty } = editorViewRef.state.selection;
        if (empty || !at || at.pos < from || at.pos > to || !hub.openNamePicker) return false;
        const original = editorViewRef.state.doc.textBetween(from, to);
        if (original.length > 60 || !NAME_LIKE.test(original.trim())) return false;
        event.preventDefault();
        openMentionMenu(editorViewRef, { name: original, from, to, nameOnly: true }, event.clientX, event.clientY);
        return true;
      }
      function suggestInPlace(editorViewRef, selected, x, y) {
        hub.openNamePicker({ x, y, kind: 'person', title: t('A name in place of “{name}”', { name: selected.name }),
          actions: [[t('Use this name'), name => {
            const state = editorViewRef.state;
            // The words may have moved while the picker was open: replace
            // them only where they still stand, else at the caret.
            const still = selected.to <= state.doc.content.size && state.doc.textBetween(selected.from, selected.to) === selected.name;
            const { from, to } = still ? selected : state.selection;
            editorViewRef.dispatch(state.tr.insertText(name, from, to));
            editorViewRef.focus();
          }]] });
      }
      function openMentionMenu(editorViewRef, mention, x, y) {
        closeMentionMenu(false);
        const menu = document.createElement('div');
        menu.className = 'manuscript-link-menu ms-mention-menu';
        menu.setAttribute('role', 'menu');
        menu.setAttribute('aria-label', mention.name);
        const actions = mention.nameOnly ? [] : mentionActions(editorViewRef, mention);
        actions.push(['name', t('Suggest a name in its place'), () => suggestInPlace(editorViewRef, mention, x, y)]);
        const buttons = actions.map(([id, label, act]) => {
          const button = document.createElement('button');
          button.type = 'button';
          button.className = 'manuscript-link-item';
          button.setAttribute('role', 'menuitem');
          button.dataset.mentionAction = id;
          button.textContent = label;
          button.addEventListener('click', () => { closeMentionMenu(id !== 'open' && id !== 'find' && id !== 'name'); act(); });
          menu.append(button);
          return button;
        });
        menu.addEventListener('keydown', event => {
          const index = buttons.indexOf(document.activeElement);
          if (event.key === 'Escape' || event.key === 'Tab') { event.preventDefault(); closeMentionMenu(); return; }
          const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
          if (step) { event.preventDefault(); buttons[(index + step + buttons.length) % buttons.length].focus(); }
          else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); buttons[event.key === 'Home' ? 0 : buttons.length - 1].focus(); }
        });
        menu.style.position = 'fixed';
        document.body.append(menu);
        const box = menu.getBoundingClientRect();
        menu.style.left = `${Math.max(4, Math.min(x, (document.documentElement.clientWidth || 0) - box.width - 4))}px`;
        menu.style.top = `${Math.max(4, Math.min(y, (document.documentElement.clientHeight || 0) - box.height - 4))}px`;
        mentionMenuNode = menu;
        document.addEventListener('mousedown', dismissMentionMenu, true);
        buttons[0].focus();
      }

      const lensPlugin = new kit.Plugin({
        key: lensKey,
        state: {
          init: (_, editorState) => lensDecorations(editorState.doc),
          apply: (tr, old, _oldState, newState) => {
            if (tr.getMeta(lensKey)) return lensDecorations(newState.doc);
            if (tr.docChanged) { scheduleLensRebuild(); return old.map(tr.mapping, tr.doc); }
            if (tr.selectionSet && hub.dimActive?.()) { scheduleLensRebuild(); return old; }
            return old;
          },
        },
        props: {
          decorations: editorState => lensKey.getState(editorState),
          // Ctrl/Cmd-click on an underlined world name opens its dossier.
          handleClick(editorViewRef, pos, event) {
            if (!event || !(event.metaKey || event.ctrlKey)) return false;
            const found = lensKey.getState(editorViewRef.state).find(pos, pos).find(row => row.spec && row.spec.mention);
            if (!found) return false;
            openLinkTarget(found.spec.mention, { reveal: true });
            return true;
          },
          handleKeyDown(editorViewRef, event) {
            if (!(event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey))) return false;
            const mention = mentionAt(editorViewRef.state, editorViewRef.state.selection.from);
            if (!mention) {
              const { from } = editorViewRef.state.selection;
              const near = editorViewRef.coordsAtPos(from);
              return openNameMenu(editorViewRef, { pos: from },
                { clientX: near.left, clientY: near.bottom + 4, preventDefault: () => event.preventDefault() });
            }
            const at = editorViewRef.coordsAtPos(mention.from);
            openMentionMenu(editorViewRef, mention, at.left, at.bottom + 4);
            return true;
          },
          handleDOMEvents: {
            // The dim follows the caret into and out of the page.
            focus() { if (hub.dimActive?.()) scheduleLensRebuild(); return false; },
            blur() { if (hub.dimActive?.()) scheduleLensRebuild(); return false; },
            contextmenu(editorViewRef, event) {
              const at = editorViewRef.posAtCoords({ left: event.clientX, top: event.clientY });
              const mention = at && mentionAt(editorViewRef.state, at.pos);
              if (!mention) return openNameMenu(editorViewRef, at, event);
              event.preventDefault();
              openMentionMenu(editorViewRef, mention, event.clientX, event.clientY);
              return true;
            },
          },
        },
      });

      /* A proposed paragraph break or list shows a ¶ where it starts, and
         that mark alone says who proposed it and when on hover: the rest
         of the paragraph is the author's text, not the suggestion. Only
         blocks are visited, never the text inside them. */
      let breakTips = { doc: null, set: null };
      const pilcrow = (kind, tip) => () => {
        const mark = document.createElement('span');
        mark.className = `ms-suggest-mark ms-suggest-mark-${kind}`;
        mark.contentEditable = 'false';
        mark.setAttribute('data-tip', tip);
        mark.textContent = '¶';
        return mark;
      };
      const suggestTipPlugin = new kit.Plugin({
        props: {
          decorations(editorState) {
            if (!Suggest) return null;
            if (breakTips.doc === editorState.doc) return breakTips.set;
            const decorations = [];
            editorState.doc.descendants((node, pos) => {
              const suggest = node.attrs.suggest;
              if (suggest && suggest.id) {
                const tip = suggestionTip(suggest.kind, node.isTextblock ? 'break' : 'list', suggest);
                // A list's mark sits at the start of its first paragraph.
                const at = node.isTextblock ? pos + 1 : Math.min(pos + 3, pos + node.nodeSize - 1);
                decorations.push(kit.Decoration.widget(at, pilcrow(suggest.kind, tip),
                  { side: -1, ignoreSelection: true, key: `${suggest.kind}:${tip}` }));
              }
              return !node.isTextblock;
            });
            breakTips = { doc: editorState.doc, set: kit.DecorationSet.create(editorState.doc, decorations) };
            return breakTips.set;
          },
        },
      });

      // The link plugin goes first so the menu owns Enter, Tab and the
      // arrows before the keymaps see them.
      const plugins = [
        linkPlugin,
        exchangePlugin,
        lensPlugin,
        suggestTipPlugin,
        buildInputRules(),
        buildKeymap(),
        kit.keymap(kit.baseKeymap),
        kit.history(),
        kit.dropCursor(),
        kit.gapCursor(),
      ];

      function stateFor(markdown) {
        return kit.EditorState.create({ doc: kit.parseMarkdown(markdown), plugins });
      }

      /* Each chapter's undo history is kept between sessions
         (manuscript-undo.js, persistent-undo.js) and comes back when the
         chapter opens again, after a reload or from another chapter. It is
         kept against the chapter's text, and replayed only onto that text. */
      const undoLogTools = typeof globalThis !== 'undefined' ? globalThis.AtlasManuscriptUndo : null;
      const keptHistory = typeof globalThis !== 'undefined' ? globalThis.AtlasPersistentUndo?.store?.() || null : null;
      const undoLog = undoLogTools && kit.Step && keptHistory ? undoLogTools.createLog(kit) : null;
      let chapterHistoryKey = null;
      const historyKeyFor = () => {
        const chapter = pane.slot?.chapter?.chapter;
        return view.worldId && view.bookId && chapter ? `manuscript:${view.worldId}:${view.bookId}:${chapter}` : null;
      };
      function keepChapterHistory() {
        const key = chapterHistoryKey;
        if (!undoLog || !key) return;
        const record = undoLog.snapshot();
        const markdown = text;
        const world = view.worldId;
        keptHistory.later(key, () => ({
          description: { editor: 'manuscript', scope: 'world', world, document: key,
            base: globalThis.AtlasPersistentUndo.hashText(markdown) },
          stacks: { undo: record.done, redo: record.undone, extra: { base: record.base } },
          // The log folds its own oldest steps into the chapter it starts
          // from; dropping one here would leave the rest unreplayable.
          limits: { steps: 1000, bytes: 64 * 1024 * 1024 },
        }), 600);
      }
      async function restoreChapterHistory(key, markdown) {
        const kept = await keptHistory.take(key, globalThis.AtlasPersistentUndo.hashText(markdown));
        // Not onto another chapter, nor over anything typed since it opened.
        if (chapterHistoryKey !== key || text !== markdown || undoLog.depth()) return;
        if (kept.status === 'stale') {
          announceInteraction('unavailable', t('Earlier undo steps set aside'),
            t('This chapter was changed elsewhere since its undo steps were kept, so they were left out.'));
          return;
        }
        if (kept.status !== 'ok') return;
        const record = { base: kept.extra?.base, done: kept.undo, undone: kept.redo };
        const restored = undoLogTools.replay(kit, record, plugins, schema);
        if (!restored || kit.serializeMarkdown(restored.doc) !== markdown) {
          keptHistory.remove(key);
          return;
        }
        editorView.updateState(restored);
        undoLog.adopt(record);
      }
      const stopHearingClears = keptHistory?.onCleared(detail => {
        if (!undoLog || (detail.world && detail.world !== view.worldId)) return;
        editorView.updateState(stateFor(text));
        undoLog.reset(editorView.state);
      });

      /* A map embed is drawn as the map; any other embed stays a chip. */
      function embedView(node, getPos) {
        const target = String(node.attrs.target || '');
        const src = figureSrc(view.worldId, target);
        if (!src || typeof document.createElement !== 'function') {
          const chip = document.createElement('span');
          chip.className = 'manuscript-embed';
          chip.setAttribute('data-embed-target', target);
          chip.textContent = kit.wikilinkLabel(node.attrs);
          return { dom: chip };
        }
        const figure = document.createElement('figure');
        figure.className = 'manuscript-embed-figure';
        figure.setAttribute('data-embed-target', target);
        figure.contentEditable = 'false';
        const image = document.createElement('img');
        image.src = src;
        const settings = Design.figureOptions(node.attrs.alias);
        image.alt = settings.caption || target;
        figure.style.width = settings.width + '%';
        figure.dataset.align = settings.align;
        image.draggable = false;
        figure.appendChild(image);
        const caption = document.createElement('figcaption');
        caption.textContent = settings.caption || t('Add a caption…');
        const edit = document.createElement('button');
        edit.type = 'button'; edit.className = 'ms-edit-figure'; edit.textContent = t('Edit map & caption');
        // The dialog edits the active pane's figure, so this pane goes active first.
        edit.addEventListener('click', event => {
          event.preventDefault();
          Promise.resolve(hub.activatePane?.(pane)).then(() => openInsertPanel('figure', { node, pos: getPos() }));
        });
        figure.appendChild(edit);
        figure.appendChild(caption);
        return { dom: figure, stopEvent: event => event.target.closest?.('.ms-edit-figure') != null };
      }

      /* A scene marker draws as an ornament with the scene's label; the
         label comes from the manifest through the hub and is refreshed by
         refreshScenes() when metadata changes. */
      function sceneView(node) {
        const box = document.createElement('div');
        box.className = 'manuscript-scene-break';
        box.setAttribute('data-scene-id', node.attrs.id);
        box.contentEditable = 'false';
        const rule = document.createElement('span');
        rule.className = 'manuscript-scene-rule';
        rule.textContent = '* * *';
        const label = document.createElement('button');
        label.type = 'button';
        label.className = 'manuscript-scene-label';
        label.textContent = hub.sceneLabelFor ? hub.sceneLabelFor(node.attrs.id, pane.slot) : t('Scene');
        label.title = t('Edit this scene in the Chapter panel');
        // The Chapter panel follows the active pane, so this pane goes active first.
        label.addEventListener('click', event => {
          event.preventDefault();
          Promise.resolve(hub.activatePane?.(pane)).then(() => hub.selectScene?.(node.attrs.id, { reveal: true }));
        });
        box.appendChild(rule);
        box.appendChild(label);
        return {
          dom: box,
          update(next) {
            if (next.type !== node.type) return false;
            label.textContent = hub.sceneLabelFor ? hub.sceneLabelFor(next.attrs.id, pane.slot) : t('Scene');
            box.setAttribute('data-scene-id', next.attrs.id);
            return true;
          },
          stopEvent: event => event.target.closest?.('.manuscript-scene-label') != null,
          ignoreMutation: () => true,
        };
      }

      /* The text an input method wrote, marked as one suggestion once it
         is done composing (manuscript-suggest.js trackComposition). */
      let composition = null;
      function finishComposition() {
        if (!composition || !editorView || editorView.composing) return;
        const base = composition.base;
        composition = null;
        if (!view.suggesting || !Suggest) return;
        const fix = Suggest.trackComposition(kit, base, editorView.state, { by: hub.suggestName?.() || '' });
        if (fix) editorView.dispatch(fix);
      }
      function suggestionView(mark) {
        const kind = mark.type.name === 'suggest_del' ? 'del' : 'ins';
        const dom = document.createElement(kind);
        dom.className = `ms-suggest ms-suggest-${kind}`;
        dom.setAttribute('data-suggestion', mark.attrs.id || '');
        const tip = suggestionTip(kind, 'text', mark.attrs);
        if (tip) dom.setAttribute('data-tip', tip);
        return { dom, ignoreMutation: mutation => mutation.type === 'attributes' };
      }

      editorView = new kit.EditorView(mount, {
        state: stateFor(''),
        editable: () => !readOnly,
        attributes: { class: 'manuscript-prose', spellcheck: 'true', 'aria-label': t('Chapter text') },
        nodeViews: {
          embed: (node, _editor, getPos) => embedView(node, getPos),
          scene_break: node => sceneView(node),
        },
        // Proposed and struck text say who suggested them and when on hover.
        markViews: Suggest ? { suggest_ins: suggestionView, suggest_del: suggestionView } : {},
        handleDOMEvents: {
          // The input method's last word can land after compositionend
          // without another transaction; mark it then.
          compositionend() {
            globalThis.setTimeout?.(finishComposition, 40);
            return false;
          },
        },
        dispatchTransaction(tr) {
          const previous = editorView.state;
          // Suggest mode keeps the edit as a tracked insertion or deletion
          // (manuscript-suggest.js). Mid-composition, an input method's
          // half-typed word is left to settle as it is, and the whole of
          // what it wrote is marked once the composition ends.
          if (view.suggesting && Suggest) {
            if (editorView.composing) {
              if (!composition) composition = { base: previous.doc };
            } else if (!composition) {
              tr = Suggest.track(kit, tr, previous, { by: hub.suggestName?.() || '' });
            }
          }
          const next = previous.apply(tr);
          editorView.updateState(next);
          if (tr.docChanged) {
            text = kit.serializeMarkdown(next.doc);
            if (undoLog) {
              undoLog.track(tr, previous, next);
              keepChapterHistory();
            }
            pane.text = text;
            handleTextChange(text, pane);
            keepCaretMidScreen();
            hub.scheduleSuggestBar?.();
            if (composition && !editorView.composing) Promise.resolve().then(finishComposition);
          }
          // The caret the tools follow and the `[[` menu are the active
          // pane's; a drop into the other pane changes its text before the
          // focus that follows makes it active.
          if (!isActive(pane)) return;
          if (tr.selectionSet || tr.docChanged) hub.onSelectionChange?.();
          syncLinkMenu();
        },
      });

      /* Positions of every scene marker, in document order. */
      function scenePositions() {
        const rows = [];
        editorView.state.doc.descendants((node, pos) => {
          if (node.type === schema.nodes.scene_break) rows.push({ id: node.attrs.id, pos });
          return !node.isTextblock;
        });
        return rows;
      }

      /* Typewriter scrolling: after a keystroke the line being written sits
         at the middle of the pane, never along its bottom edge.

         Measuring the caret forces the browser to lay the chapter out, so it
         waits for the frame that is about to be drawn anyway rather than
         interrupting the keystroke that asked for it. */
      let caretPending = false;
      function keepCaretMidScreen() {
        const frame = typeof globalThis !== 'undefined' && typeof globalThis.requestAnimationFrame === 'function'
          ? globalThis.requestAnimationFrame : null;
        if (!frame) { alignCaret(); return; }
        if (caretPending) return;
        caretPending = true;
        frame(() => { caretPending = false; alignCaret(); });
      }

      function alignCaret() {
        const box_ = el(pane.ids.pane);
        if (!box_ || typeof editorView.coordsAtPos !== 'function'
            || typeof box_.getBoundingClientRect !== 'function') return;
        try {
          const coords = editorView.coordsAtPos(editorView.state.selection.head);
          const box = box_.getBoundingClientRect();
          const caretY = coords.top - box.top;
          const middle = box_.clientHeight / 2;
          const drift = caretY - middle;
          if (Math.abs(drift) > 24) box_.scrollTop = Math.max(0, box_.scrollTop + drift);
        } catch (error) { /* a position outside the view: leave the scroll alone */ }
      }
      if (textarea) textarea.classList?.add?.('hidden');
      mount.classList?.remove?.('hidden');
      listen(editorView.dom, 'blur', () => { closeLinkMenu(); flush(); });

      function syncLinkMenu() {
        const selection = editorView.state.selection;
        if (!selection.empty || !selection.$from.parent.isTextblock) { closeLinkMenu(); return; }
        const found = linkQueryBefore(textBeforeCursor(editorView.state));
        if (!found) { closeLinkMenu(); return; }
        openLinkMenu(found.query, selection.$from.pos - found.length);
      }

      return {
        kind: 'prosemirror',
        view: editorView,
        getText: () => text,
        setText(markdown) {
          const key = historyKeyFor();
          const sameChapter = Boolean(key) && key === chapterHistoryKey;
          if (markdown === text && (sameChapter || !key)) return;
          text = markdown;
          editorView.updateState(stateFor(markdown));
          closeLinkMenu();
          if (!undoLog) return;
          undoLog.reset(editorView.state);
          chapterHistoryKey = key;
          if (!key) return;
          // The chapter's text replaced in place (find and replace, a moved
          // scene) takes its undo steps with it, as it always has.
          if (sameChapter) keptHistory.remove(key);
          else restoreChapterHistory(key, markdown);
        },
        setReadOnly(flag) {
          readOnly = Boolean(flag);
          editorView.setProps({ editable: () => !readOnly });
        },
        focus() { editorView.focus(); },
        refreshLenses() { editorView.dispatch(editorView.state.tr.setMeta(lensKey, true)); },
        /* Redraw scene labels after metadata changes, without touching the text. */
        refreshScenes() {
          if (typeof mount.querySelectorAll !== 'function') return;
          mount.querySelectorAll('.manuscript-scene-break').forEach(box => {
            const label = box.querySelector('.manuscript-scene-label');
            if (label && hub.sceneLabelFor) label.textContent = hub.sceneLabelFor(box.getAttribute('data-scene-id'), pane.slot);
          });
        },
        /* A scene break from the panel lands after the current paragraph
           (or at the chapter's end when the caret never moved), never in
           the middle of a word; the toolbar's Scene command splits at the
           caret like Enter. */
        insertSceneBreak(id, { atParagraphEnd = true } = {}) {
          const maker = typeof kit.sceneBreakNode === 'function' ? kit.sceneBreakNode : null;
          if (!maker) { this.insertText(`\n\n<!-- atlas:scene id=${id} -->\n\n`); return; }
          const editorState = editorView.state;
          let tr;
          if (atParagraphEnd) {
            const { $head, from } = editorState.selection;
            const untouched = from <= 1;
            const at = untouched ? editorState.doc.content.size
              : ($head.parent.isTextblock ? $head.after($head.depth) : from);
            tr = editorState.tr.insert(at, maker(id));
            tr = tr.setSelection(kit.Selection.near(tr.doc.resolve(Math.min(tr.doc.content.size, at + 1)), 1));
          } else {
            tr = editorState.tr.replaceSelectionWith(maker(id), false);
          }
          editorView.dispatch(tr.scrollIntoView());
          editorView.focus();
        },
        /* The scene the caret is in, as an index into chapterScenes(). */
        currentSceneIndex() {
          const head = editorView.state.selection.head;
          const markers = scenePositions();
          const before = markers.filter(marker => marker.pos <= head).length;
          const hasOpening = markers.length === 0 || markers[0].pos > 1;
          return hasOpening ? before : Math.max(0, before - 1);
        },
        goToScene(index) {
          const markers = scenePositions();
          const hasOpening = markers.length === 0 || markers[0].pos > 1;
          let tr = editorView.state.tr;
          let doc = tr.doc;
          let pos;
          if (hasOpening && index === 0) pos = 1;
          else {
            const marker = markers[hasOpening ? index - 1 : index];
            if (!marker) return false;
            // A newly linked scene can be only its atomic marker. Give the
            // author a real paragraph to type in, retaining that marker and
            // its metadata instead of selecting the ornament itself.
            if (!readOnly && marker.pos + doc.nodeAt(marker.pos).nodeSize === doc.content.size) {
              tr = tr.insert(doc.content.size, schema.nodes.paragraph.create());
              doc = tr.doc;
            }
            pos = Math.min(doc.content.size, marker.pos + 2);
          }
          const selection = kit.Selection.near(doc.resolve(Math.max(0, Math.min(pos, doc.content.size))), 1);
          editorView.dispatch(tr.setSelection(selection).scrollIntoView());
          editorView.focus();
          return true;
        },
        acceptLink(row, from) {
          const editorState = editorView.state;
          const to = editorState.selection.from;
          // The page keeps its full name as the target; the prose shows the
          // place's own name ([[Aearil (phys_0208)|Aearil]]).
          const name = row.display_title || linkTargetName(row.title);
          const target = row.kind === 'world' ? row.path.replace(/\.md$/, '') : row.title;
          let tr = editorState.tr.replaceWith(from, to,
            kit.wikilinkNode(target, name !== target ? name : null));
          const end = Math.min(tr.doc.content.size, from + 3);
          const after = tr.doc.textBetween(from + 1, end, undefined, LEAF);
          if (after === ']]') tr = tr.delete(from + 1, from + 3);
          editorView.dispatch(tr.setSelection(kit.TextSelection.create(tr.doc, from + 1)));
          editorView.focus();
        },
        insertLink(title) {
          const { from, to } = editorView.state.selection;
          const doc = editorView.state.doc;
          const before = doc.textBetween(Math.max(0, from - 1), from, '', LEAF);
          const after = doc.textBetween(to, Math.min(doc.content.size, to + 1), '', LEAF);
          const nodes = [];
          if (before && !/\s/.test(before)) nodes.push(schema.text(' '));
          nodes.push(kit.wikilinkNode(title));
          if (after && !/[\s.,!?;:]/.test(after)) nodes.push(schema.text(' '));
          const tr = editorView.state.tr.replaceSelection(
            new kit.Slice(kit.Fragment.fromArray(nodes), 0, 0));
          editorView.dispatch(tr.scrollIntoView());
          editorView.focus();
        },
        insertFigure(path, caption) {
          const editorState = editorView.state;
          const maker = typeof kit.embedNode === 'function' ? kit.embedNode : null;
          if (!maker) {
            const tr = editorState.tr.insertText(`![[${path}${caption ? '|' + caption : ''}]]`);
            editorView.dispatch(tr.scrollIntoView());
            editorView.focus();
            return;
          }
          const tr = editorState.tr.replaceSelectionWith(maker(path, caption || null), false);
          editorView.dispatch(tr.scrollIntoView());
          editorView.focus();
        },
        insertText(value) {
          editorView.dispatch(editorView.state.tr.insertText(value).scrollIntoView());
          editorView.focus();
        },
        selectionText() {
          const { from, to } = editorView.state.selection;
          return editorView.state.doc.textBetween(from, to, ' ', LEAF);
        },
        prepareCut() {
          const state = editorView.state;
          const { from, to, empty } = state.selection;
          if (empty) return null;
          const tr = state.tr.deleteSelection();
          return { before: text, markdown: kit.serializeMarkdown(tr.doc),
            excerpt: kit.serializeMarkdown(state.doc.cut(from, to)).trimEnd(),
            apply: () => { if (editorView.state === state) editorView.dispatch(tr.scrollIntoView()); } };
        },
        prepareInsertMarkdown(value) {
          const state = editorView.state;
          const doc = kit.parseMarkdown(value);
          const tr = state.tr.setSelection(kit.TextSelection.create(state.doc, state.selection.to))
            .replaceSelection(kit.Slice.maxOpen(doc.content));
          return { before: text, markdown: kit.serializeMarkdown(tr.doc),
            apply: () => { if (editorView.state === state) editorView.dispatch(tr.scrollIntoView()); } };
        },
        insertPlaceholder() {
          const state = editorView.state;
          const at = state.selection.to, value = '[TODO: detail]';
          const tr = state.tr.insertText(value, at, at);
          editorView.dispatch(tr.setSelection(kit.TextSelection.create(tr.doc, at, at + value.length)).scrollIntoView());
          editorView.focus();
        },
        replaceSelection(value) {
          const { from, to } = editorView.state.selection;
          const tr = editorView.state.tr.insertText(value, from, to);
          editorView.dispatch(tr.setSelection(kit.TextSelection.create(tr.doc, from, from + value.length)).scrollIntoView());
        },
        /* Select the next match of a pattern after the selection, wrapping. */
        findNext(pattern, { fromStart = false, proseOnly = false } = {}) {
          const doc = editorView.state.doc;
          const after = fromStart ? 0 : editorView.state.selection.to;
          let first = null;
          let found = null;
          doc.descendants((node, pos) => {
            if (!node.isTextblock) return true;
            if (proseOnly && node.type.name === 'code_block') return false;
            const text = node.textBetween(0, node.content.size, '', LEAF);
            pattern.lastIndex = 0;
            let hit;
            while ((hit = pattern.exec(text))) {
              if (!hit[0]) { pattern.lastIndex += 1; continue; }
              const at = { from: pos + 1 + hit.index, to: pos + 1 + hit.index + hit[0].length, text: hit[0] };
              if (proseOnly) {
                let code = false;
                doc.nodesBetween(at.from, at.to, node => { if (node.marks.some(mark => mark.type.name === 'code')) code = true; });
                if (code) continue;
              }
              if (!first) first = at;
              if (!found && at.from >= after) found = at;
            }
            return false;
          });
          const target = found || first;
          if (!target) return null;
          editorView.dispatch(editorView.state.tr.setSelection(kit.TextSelection.create(doc, target.from, target.to)).scrollIntoView());
          editorView.focus();
          return target;
        },
        /* Notes: a mark over the selected words. */
        addNote(id) {
          const { from, to, empty } = editorView.state.selection;
          if (empty || typeof kit.noteMark !== 'function') return false;
          editorView.dispatch(editorView.state.tr.addMark(from, to, kit.noteMark(id)).scrollIntoView());
          return true;
        },
        noteRanges() {
          const rows = new Map();
          editorView.state.doc.descendants((node, pos) => {
            if (!node.isText) return true;
            const mark = node.marks.find(item => item.type.name === 'note');
            if (!mark) return true;
            const id = mark.attrs.id;
            const row = rows.get(id) || { id, from: pos, to: pos + node.nodeSize, text: '' };
            row.to = Math.max(row.to, pos + node.nodeSize);
            row.text += node.text;
            rows.set(id, row);
            return true;
          });
          return Array.from(rows.values());
        },
        removeNote(id) {
          const type = schema.marks.note;
          if (!type) return false;
          const tr = editorView.state.tr;
          let changed = false;
          editorView.state.doc.descendants((node, pos) => {
            if (!node.isText) return true;
            if (node.marks.some(item => item.type === type && item.attrs.id === id)) {
              tr.removeMark(pos, pos + node.nodeSize, type);
              changed = true;
            }
            return true;
          });
          if (changed) editorView.dispatch(tr);
          return changed;
        },
        selectNote(id) {
          const row = this.noteRanges().find(item => item.id === id);
          if (!row) return false;
          editorView.dispatch(editorView.state.tr.setSelection(kit.TextSelection.create(editorView.state.doc, row.from, row.to)).scrollIntoView());
          editorView.focus();
          return true;
        },
        /* Suggestions: the one at the caret or the next (step 1) or
           previous (-1), selected; and accepting or rejecting it, or all. */
        selectSuggestion(step = 1) {
          if (!Suggest) return null;
          const { from, to } = editorView.state.selection;
          const row = Suggest.near(editorView.state.doc, step < 0 ? from : step > 0 ? to : from, step);
          if (!row) return null;
          const doc = editorView.state.doc;
          const selection = row.type === 'text' ? kit.TextSelection.create(doc, row.from, row.to)
            : kit.Selection.near(doc.resolve(Math.min(row.from, doc.content.size)));
          editorView.dispatch(editorView.state.tr.setSelection(selection).scrollIntoView());
          editorView.focus();
          return row;
        },
        resolveSuggestion(accept, all = false) {
          if (!Suggest) return false;
          const state = editorView.state;
          const row = all ? null : Suggest.near(state.doc, state.selection.from, 0);
          if (!all && !row) return false;
          const tr = Suggest.resolve(state, row ? [row.id] : null, accept, kit);
          if (!tr.docChanged) return false;
          editorView.dispatch(tr.scrollIntoView());
          // On to the next one, so a run of suggestions is gone through in order.
          if (!all) this.selectSuggestion(0);
          editorView.focus();
          return true;
        },
        goToHeading(index) {
          const positions = [];
          editorView.state.doc.descendants((node, pos) => {
            if (node.type === schema.nodes.heading && (node.attrs.level === 2 || node.attrs.level === 3)) {
              positions.push(pos + 1);
            }
          });
          const pos = positions[index];
          if (!Number.isFinite(pos)) return false;
          editorView.dispatch(editorView.state.tr.setSelection(
            kit.TextSelection.create(editorView.state.doc, pos)).scrollIntoView());
          editorView.focus();
          return true;
        },
        command(name) {
          const commands = {
            bold: toggleMarkLikeWord(schema.marks.strong),
            italic: toggleMarkLikeWord(schema.marks.em),
            heading: kit.setBlockType(schema.nodes.heading, { level: 2 }),
            heading1: kit.setBlockType(schema.nodes.heading, { level: 1 }),
            heading3: kit.setBlockType(schema.nodes.heading, { level: 3 }),
            paragraph: kit.setBlockType(schema.nodes.paragraph),
            quote: kit.wrapIn(schema.nodes.blockquote),
            list: kit.wrapInList(schema.nodes.bullet_list),
            numbered: kit.wrapInList(schema.nodes.ordered_list),
            undo: kit.undo,
            redo: kit.redo,
            break: (editorState, dispatch) => {
              if (dispatch) {
                dispatch(editorState.tr.replaceSelectionWith(
                  schema.nodes.horizontal_rule.create()).scrollIntoView());
              }
              return true;
            },
            scene: (editorState, dispatch) => {
              if (dispatch) {
                const id = hub.nextSceneId ? hub.nextSceneId() : 's1';
                dispatch(editorState.tr.replaceSelectionWith(kit.sceneBreakNode(id), false).scrollIntoView());
              }
              return true;
            },
            pagebreak: (editorState, dispatch) => {
              if (dispatch) dispatch(editorState.tr.replaceSelectionWith(schema.nodes.page_break.create()).scrollIntoView());
              return true;
            },
            link: (editorState, dispatch) => {
              if (dispatch) dispatch(editorState.tr.insertText('[['));
              return true;
            },
            suggest: () => { hub.toggleSuggesting?.(); return true; },
          };
          if (name.startsWith('align-') || name === 'indent' || name === 'outdent' || name.startsWith('style-')) {
            const { from, to } = editorView.state.selection;
            const tr = editorView.state.tr;
            editorView.state.doc.nodesBetween(from, to, (node, pos) => {
              if (!['paragraph', 'heading'].includes(node.type.name)) return;
              const attrs = { ...node.attrs };
              if (name.startsWith('align-')) attrs.align = name.slice(6);
              else if (name.startsWith('style-')) attrs.style = name.slice(6) === 'plain' ? null : name.slice(6);
              else attrs.indent = Math.max(0, Math.min(4, (attrs.indent || 0) + (name === 'indent' ? 1 : -1)));
              tr.setNodeMarkup(pos, undefined, attrs);
            });
            editorView.dispatch(tr.scrollIntoView()); editorView.focus(); return true;
          }
          const run = commands[name];
          if (!run) return false;
          const applied = run(editorView.state, editorView.dispatch, editorView);
          editorView.focus();
          return applied;
        },
        destroy() {
          if (lensTimer) { cancel(lensTimer); lensTimer = null; }
          stopHearingClears?.();
          editorView.destroy();
        },
      };
    }

    function mountSurface(pane = ctx.activePane()) {
      // GFM tables cannot round-trip through the rich CommonMark schema.
      const sourceMode = currentStyle().page_layout === 'rulebook'
        || /^[ \t>]*\|?[ \t]*:?-{3,}:?[ \t]*\|/m.test(pane.slot.text);
      const bookKey = `${view.worldId}/${view.bookId}`;
      const changeBook = pane.sourceBook && pane.sourceBook !== bookKey;
      if ((sourceMode && pane.surface?.kind === 'prosemirror')
          || (changeBook && !sourceMode && pane.surface?.kind === 'textarea')) {
        pane.surface.destroy();
        pane.surface = null;
        pane.text = null;
        el(pane.ids.mount)?.classList?.add?.('hidden');
        el(pane.ids.editor)?.classList?.remove?.('hidden');
      }
      if (pane.surface) return pane.surface;
      const textarea = el(pane.ids.editor);
      const mount = el(pane.ids.mount);
      let surface = null;
      if (!sourceMode && editorKit && mount && typeof editorKit.EditorView === 'function') {
        try {
          surface = createProseMirrorSurface(mount, textarea, pane);
        } catch (error) {
          surface = null;
          announceInteraction('unavailable', t('Rich editor unavailable'),
            t('The editor kit did not start; the plain text editor is in use.'));
        }
      }
      if (!surface) surface = createTextareaSurface(textarea);
      pane.surface = surface;
      pane.sourceBook = sourceMode ? bookKey : null;
      if (pane === panes.main) {
        const format = el(ids.format);
        if (format) format.classList?.toggle?.('hidden', surface.kind !== 'prosemirror');
      }
      return surface;
    }

    function pushTextToSurface(pane = ctx.activePane()) {
      if (!pane.surface) return;
      // The chapter the surface now shows (manuscript.js handleTextChange).
      pane.surfaceChapter = pane.slot.chapter || null;
      if (pane.text === pane.slot.text) return;
      pane.text = pane.slot.text;
      pane.surface.setText(pane.slot.text);
      scheduleSuggestBar();
    }

    /* A chapter opens at its first line. The pane is one scrolling box for
       every chapter in the book, so without this it keeps the scroll of the
       chapter before — which reads as a book that opens in the middle. */
    function scrollEditorToTop(pane = ctx.activePane()) {
      const box = el(pane.ids.pane);
      if (box) box.scrollTop = 0;
    }

    /* Replace the whole chapter text from outside the surface (find &
       replace, a new scene) and treat it as the author's own edit. */
    function replaceText(markdown) {
      editor.text = markdown;
      view.text = markdown;
      editor.surface?.setText(markdown);
      writeDraft();
      setStatus('unsaved');
      render();
      scheduleAutosave();
    }

    // ------------------------------------------------------------------
    // `[[` completion
    // ------------------------------------------------------------------

    /* A region world's own towns and divisions have dossiers but no vault
       page: they are offered beside the pages, from the gazetteer. */
    const regionTargets = new WeakMap();
    function placeTargets() {
      const gazetteer = view.gazetteer;
      if (!gazetteer) return [];
      if (!regionTargets.has(gazetteer)) {
        regionTargets.set(gazetteer, (gazetteer.entries || [])
          // ... and the constellations, whose vault pages come only with a packed vault.
          .filter(entry => entry.kind === 'regionplaces' || entry.kind === 'regiondivisions'
            || (entry.kind === 'sky' && entry.id !== 'sky:overview'))
          .map(entry => ({ title: entry.name, path: '', kind: entry.kind, label: entry.kind_label || '',
            rank: entry.rank })));
      }
      return regionTargets.get(gazetteer);
    }

    /* A generated page is filed under a file-safe stem: Aeledor's Watch is
       "Aeledors Watch.md". The gazetteer knows which page is whose, so the
       menu shows, and the prose keeps, the place's own name, with the
       stem as the link's target ([[Aeledors Watch|Aeledor's Watch]]). */
    const namedTargets = new WeakMap();
    function vaultTargets() {
      const targets = view.linkTargets || [];
      const entries = view.gazetteer?.entries;
      if (!entries?.length || !targets.length) return targets;
      const memo = namedTargets.get(targets);
      if (memo?.gazetteer === view.gazetteer) return memo.rows;
      const names = new Map();
      for (const entry of entries) if (entry.page && entry.name) names.set(entry.page, String(entry.name));
      const rows = targets.map(row => {
        const name = !row.display_title && names.get(row.path);
        return name && name !== row.title ? { ...row, display_title: name } : row;
      });
      namedTargets.set(targets, { gazetteer: view.gazetteer, rows });
      return rows;
    }

    function openLinkMenu(query, from) {
      linkMenu.open = true;
      linkMenu.query = query;
      linkMenu.from = from;
      linkMenu.items = filterLinkTargets([...placeTargets(), ...vaultTargets()], query);
      linkMenu.index = Math.min(linkMenu.index, Math.max(0, linkMenu.items.length - 1));
      if ((!view.linkTargets || !view.gazetteer) && !linkMenu.loading) {
        // Asked once per menu: a read that fails is not asked again on
        // every keystroke.
        linkMenu.loading = true;
        Promise.all([loadLinkTargets(), loadGazetteer()]).catch(() => null).then(() => {
          if (linkMenu.open) openLinkMenu(linkMenu.query, linkMenu.from);
        });
      }
      renderLinkMenu();
    }

    function closeLinkMenu() {
      if (!linkMenu.open) return;
      linkMenu.open = false;
      linkMenu.loading = false;
      linkMenu.items = [];
      linkMenu.index = 0;
      renderLinkMenu();
    }

    function moveLinkMenu(step) {
      if (!linkMenu.items.length) return;
      linkMenu.index = (linkMenu.index + step + linkMenu.items.length) % linkMenu.items.length;
      renderLinkMenu();
    }

    function acceptLinkItem(row) {
      const surface = editor.surface;
      if (!row || !surface || surface.kind !== 'prosemirror') return;
      surface.acceptLink(row, linkMenu.from);
      closeLinkMenu();
    }

    function renderLinkMenu() {
      // The menu belongs to the pane being typed in: the active one.
      const active = ctx.activePane();
      const menu = el(active.ids.linkMenu);
      if (!menu) return;
      const surface = active.surface;
      if (!linkMenu.open || !surface || surface.kind !== 'prosemirror') {
        menu.classList?.add?.('hidden');
        menu.innerHTML = '';
        return;
      }
      const items = linkMenu.items;
      if (!items.length) {
        const loading = !view.linkTargets;
        menu.innerHTML = `<li class="manuscript-link-empty">${escapeHtml(loading ? t('Looking up vault pages…')
          : (linkMenu.query ? t('No vault page matches “{query}”. Type ]] to link it anyway.', { query: linkMenu.query })
            : t('Type a name to search the vault.')))}</li>`;
      } else {
        menu.innerHTML = items.map((row, index) =>
          `<li><button type="button" class="manuscript-link-item${index === linkMenu.index ? ' active' : ''}"
              data-tip="Insert a link to this world entry in the chapter." data-index="${index}" role="option" aria-selected="${index === linkMenu.index}">
            <span class="manuscript-link-title">${escapeHtml(row.display_title || linkTargetName(row.title))}</span>
            <span class="manuscript-link-kind">${escapeHtml(row.label ? t(row.label) : row.kind || '')}</span>
          </button></li>`).join('');
      }
      menu.classList?.remove?.('hidden');
      const pane = el(active.ids.pane);
      const editorView = surface.view;
      if (pane && editorView && typeof editorView.coordsAtPos === 'function'
          && typeof pane.getBoundingClientRect === 'function') {
        try {
          const coords = editorView.coordsAtPos(
            Math.min(linkMenu.from + 2, editorView.state.doc.content.size));
          const box = pane.getBoundingClientRect();
          menu.style.left = `${Math.max(8, coords.left - box.left)}px`;
          menu.style.top = `${coords.bottom - box.top + pane.scrollTop + 6}px`;
        } catch (error) { /* keep the last position */ }
      }
    }

    // ------------------------------------------------------------------
    // Figures and the Insert dialog
    // ------------------------------------------------------------------

    function renderFigures() {
      const select = el(ids.figure);
      if (!select) return;
      const rows = view.figures || [];
      // What each picture is, in the reader's language, not the list's id.
      const KINDS = { map: 'Map', 'city plan': 'City plan', arms: 'Arms', plate: 'Atlas plate' };
      const option = row => {
        // An older list row may carry no label; its file still names it.
        const label = String(row.label || row.title || row.path || '');
        const kind = String(KINDS[row.kind] || row.kind || '');
        return `<option value="${escapeHtml(row.path)}">${escapeHtml(row.kind === 'map' ? t(label) : label)}${kind ? ` · ${escapeHtml(t(kind))}` : ''}</option>`;
      };
      select.innerHTML = '<option value="" data-i18n="Insert map">Insert map</option>' + rows.map(option).join('');
      select.disabled = rows.length === 0 || !view.chapter || Boolean(view.conflict || view.draftBusy);
      const cover = el('manuscript-cover-map');
      if (cover) {
        cover.innerHTML = '<option value="" data-i18n="No image · typography only">No image · typography only</option>' + rows.map(option).join('');
        cover.value = currentStyle().cover_image;
      }
    }

    function insertFigure(path, fallbackCaption = '') {
      const surface = editor.surface;
      if (!view.chapter || view.conflict || view.draftBusy || !surface || !isFigurePath(path)) return;
      const row = (view.figures || []).find(item => item.path === path);
      const caption = row ? row.label : String(fallbackCaption || '');
      if (surface.kind === 'prosemirror') surface.insertFigure(path, caption);
      else surface.insertText(`![[${path}${caption ? '|' + caption : ''}]]`);
    }

    let insertTarget = null;
    function openInsertPanel(kind, existing = null, path = '') {
      const surface = editor.surface;
      if (!view.chapter || !surface || surface.kind !== 'prosemirror') return;
      const dialog = el('manuscript-insert-dialog');
      if (!dialog?.showModal) return;
      const editorView = surface.view;
      const selection = editorView.state.selection;
      insertTarget = { kind, existing, path, world: view.worldId, chapter: view.chapter.chapter,
        book: view.bookId, from: selection.from, to: selection.to };
      const target = el('insert-chapter');
      if (target) target.textContent = view.chapter.title || view.chapter.chapter;
      el('manuscript-insert-title').textContent = kind === 'figure' ? t('Map and caption') : t('Insert or edit link');
      el('manuscript-figure-fields').hidden = kind !== 'figure';
      el('manuscript-link-fields').hidden = kind !== 'link';
      el('manuscript-insert-error').textContent = '';
      el('manuscript-insert-remove').hidden = !existing;
      el('manuscript-insert-remove').textContent = kind === 'figure' ? t('Remove map') : t('Remove link');
      if (kind === 'figure') {
        const row = (view.figures || []).find(row => row.path === path);
        const options = Design.figureOptions(existing?.node.attrs.alias || row?.label || '');
        el('manuscript-caption').value = options.caption;
        el('manuscript-figure-width').value = String(options.width);
        el('manuscript-figure-align').value = options.align;
        el('manuscript-figure-preview').src = figureSrc(view.worldId, existing?.node.attrs.target || path);
      } else {
        const selected = editorView.state.doc.textBetween(selection.from, selection.to, ' ');
        const node = selection.node;
        const mark = selection.$from.marks().find(mark => mark.type.name === 'link');
        insertTarget.hasLink = Boolean(mark);
        if (node?.type.name === 'wikilink') {
          insertTarget.existing = { node, pos: selection.from };
          el('manuscript-link-kind').value = 'vault';
          el('manuscript-link-address').value = node.attrs.target;
          el('manuscript-link-label').value = node.attrs.alias || node.attrs.target;
        } else {
          el('manuscript-link-kind').value = 'web';
          el('manuscript-link-address').value = mark?.attrs.href || '';
          if (mark && selection.empty) {
            const parent = selection.$from.parent;
            let offset = selection.$from.start();
            parent.forEach(child => {
              if (child.marks.some(item => item.eq(mark))) {
                if (offset <= selection.from && offset + child.nodeSize >= selection.from) {
                  insertTarget.from = offset; insertTarget.to = offset + child.nodeSize;
                }
              }
              offset += child.nodeSize;
            });
          }
          el('manuscript-link-label').value = selected || editorView.state.doc.textBetween(insertTarget.from, insertTarget.to, ' ');
        }
      }
      el('manuscript-insert-remove').hidden = !(insertTarget.existing || insertTarget.hasLink);
      dialog.showModal();
      el(kind === 'figure' ? 'manuscript-caption' : 'manuscript-link-label')?.focus?.();
    }

    function applyInsertPanel(remove = false) {
      const target = insertTarget;
      if (!target || target.world !== view.worldId || target.book !== view.bookId || target.chapter !== view.chapter?.chapter) {
        el('manuscript-insert-error').textContent = t('The open chapter changed. Close this panel and try again.'); return;
      }
      const editorView = editor.surface.view, kit = editorKit;
      let tr = editorView.state.tr;
      if (remove) {
        if (target.kind === 'figure' && target.existing) {
          tr = tr.delete(target.existing.pos, target.existing.pos + target.existing.node.nodeSize);
        } else if (target.existing?.node.type.name === 'wikilink') {
          const node = target.existing.node;
          tr = tr.replaceWith(target.existing.pos, target.existing.pos + node.nodeSize,
            kit.schema.text(node.attrs.alias || node.attrs.target));
        } else {
          tr = tr.removeMark(target.from, target.to, kit.schema.marks.link);
        }
      } else if (target.kind === 'figure') {
        const alias = Design.figureAlias(el('manuscript-caption').value, el('manuscript-figure-width').value, el('manuscript-figure-align').value);
        if (target.existing) tr = tr.setNodeMarkup(target.existing.pos, undefined, { ...target.existing.node.attrs, alias });
        else tr = tr.replaceSelectionWith(kit.embedNode(target.path, alias), false);
      } else {
        const label = el('manuscript-link-label').value.trim();
        const address = el('manuscript-link-address').value.trim();
        const vault = el('manuscript-link-kind').value === 'vault';
        if (!address || (!vault && !/^(https?:\/\/|mailto:)[^\s<>]+$/i.test(address)) || (vault && /[\[\]\r\n|]/.test(address))) {
          el('manuscript-insert-error').textContent = t('Enter a vault page name or a complete https://, http:// or mailto: link.'); return;
        }
        const node = vault ? kit.wikilinkNode(address, label || null)
          : kit.schema.text(label || address, [kit.schema.marks.link.create({ href: address })]);
        tr = tr.replaceWith(target.from, target.to, node);
      }
      editorView.dispatch(tr.scrollIntoView());
      el('manuscript-insert-dialog').close(); insertTarget = null; editorView.focus();
    }

    async function removeFromInsertPanel() {
      const target = insertTarget;
      if (!target) return;
      const dialog = el('manuscript-insert-dialog');
      const kind = target.kind === 'figure' ? 'map' : 'link';
      // Native modal dialogs make the shared confirmation overlay inert.
      dialog.close();
      const confirmed = await requestConfirmation({
        eyebrow: t('Manuscript'),
        title: kind === 'map' ? t('Remove this map from the chapter?') : t('Remove this link from the chapter?'),
        description: kind === 'map'
          ? t('The figure and its caption leave the text. Undo in the editor brings it back.')
          : t('The link leaves the text; the words stay. Undo in the editor brings it back.'),
        confirmLabel: kind === 'map' ? t('Remove map') : t('Remove link'),
      });
      if (insertTarget !== target || target.world !== view.worldId
          || target.book !== view.bookId || target.chapter !== view.chapter?.chapter) return;
      if (!confirmed) { dialog.showModal(); return; }
      applyInsertPanel(true);
    }

    /* Both panes: a lens switched on or off shows in the chapter beside too. */
    /* Suggest mode is the author's, for every pane, and lasts until they
       turn it off; it is not saved. The bar under the strip counts the
       chapter's suggestions (from its Markdown, no pass over the page) and
       goes through them. */
    let suggestTimer = null;
    /* Who is suggesting: the name typed in the bar, kept for next time, or
       else the book's author. */
    const SUGGEST_NAME_KEY = 'cartovox.manuscriptSuggestName.v1';
    const suggestStorage = () => deps.storage ?? globalThis.localStorage ?? null;
    function storedSuggestName() {
      try {
        const store = suggestStorage();
        return String(store?.getItem?.(SUGGEST_NAME_KEY) || '');
      } catch (error) {
        return '';
      }
    }
    function suggestName() {
      const typed = Suggest ? Suggest.cleanName(storedSuggestName()) : '';
      return typed || String(hub.currentStyle?.()?.author || '').trim();
    }
    function keepSuggestName(name) {
      try {
        const store = suggestStorage();
        if (name) store?.setItem?.(SUGGEST_NAME_KEY, name);
        else store?.removeItem?.(SUGGEST_NAME_KEY);
      } catch (error) { /* ignore */ }
    }
    function toggleSuggesting(flag = !view.suggesting) {
      view.suggesting = Boolean(flag);
      renderSuggestBar();
      editor.surface?.focus?.();
    }
    function scheduleSuggestBar() {
      if (suggestTimer) return;
      suggestTimer = schedule(() => { suggestTimer = null; renderSuggestBar(); }, 250);
    }
    function renderSuggestBar() {
      const bar = el('manuscript-suggest-bar');
      const toggle = document.querySelector?.('[data-format="suggest"]');
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.suggesting ? 'true' : 'false');
        toggle.classList?.toggle?.('active', Boolean(view.suggesting));
      }
      if (!bar) return;
      const name = el('manuscript-suggest-name');
      if (name && name !== document.activeElement) name.value = storedSuggestName();
      const surface = editor.surface;
      const count = Suggest && surface?.kind === 'prosemirror' && view.chapter ? Suggest.count(surface.getText()) : 0;
      bar.classList?.toggle?.('hidden', !(surface?.kind === 'prosemirror' && view.chapter && (view.suggesting || count)));
      const say = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const label = el('manuscript-suggest-count');
      if (label) {
        label.textContent = count === 0
          ? say(view.suggesting ? 'Suggesting: your edits are marked for review.' : 'No suggestions.')
          : say(count === 1 ? '1 suggestion' : '{count} suggestions', { count });
      }
      for (const id of ['manuscript-suggest-prev', 'manuscript-suggest-next', 'manuscript-suggest-accept',
        'manuscript-suggest-reject', 'manuscript-suggest-accept-all', 'manuscript-suggest-reject-all']) {
        if (el(id)) el(id).disabled = !count || Boolean(view.conflict);
      }
    }

    function refreshLenses() {
      for (const pane of allPanes()) pane.surface?.refreshLenses?.();
    }

    function bind() {
      for (const pane of allPanes()) {
        listen(el(pane.ids.editor), 'input', onInput);
        listen(el(pane.ids.editor), 'blur', () => { flush(); });
      }
      /* Bound by id, not through the format row: the Write shell files
         Note under Chapter tools, outside that row. */
      listen(el('manuscript-note-add-toolbar'), 'click', () => { hub.addNote?.(); });
      for (const [format, level] of [['heading1', 1], ['heading', 2], ['heading3', 3]]) {
        const heading = el(ids.format)?.querySelector?.(`[data-format="${format}"]`);
        heading?.setAttribute?.('data-tip', t('Format the current paragraph as a level {level} heading.', {level}));
      }
      listen(el(ids.format), 'click', event => {
        const button = event?.target?.closest?.('[data-format]');
        const surface = editor.surface;
        if (!button || !surface || surface.kind !== 'prosemirror') return;
        event.preventDefault?.();
        surface.command(button.dataset.format);
        const menu = button.closest?.('.ms-layout-menu');
        if (menu) menu.open = false;
      });
      listen(el(ids.format), 'mousedown', event => {
        // Keep the selection in the editor while a toolbar button is pressed.
        if (event?.target?.closest?.('[data-format]')) event.preventDefault?.();
      });
      /* The review bar acts on the active pane's chapter. Its buttons keep
         the editor's selection while pressed, as the strip's do. */
      const review = {
        'manuscript-suggest-prev': surface => surface.selectSuggestion(-1),
        'manuscript-suggest-next': surface => surface.selectSuggestion(1),
        'manuscript-suggest-accept': surface => surface.resolveSuggestion(true),
        'manuscript-suggest-reject': surface => surface.resolveSuggestion(false),
        'manuscript-suggest-accept-all': surface => surface.resolveSuggestion(true, true),
        'manuscript-suggest-reject-all': surface => surface.resolveSuggestion(false, true),
      };
      for (const [id, run] of Object.entries(review)) {
        listen(el(id), 'mousedown', event => event.preventDefault());
        listen(el(id), 'click', () => {
          const surface = editor.surface;
          if (surface?.kind !== 'prosemirror' || !surface.selectSuggestion || view.conflict) return;
          run(surface);
          renderSuggestBar();
        });
      }
      listen(el('manuscript-suggest-name'), 'change', event => {
        keepSuggestName(Suggest ? Suggest.cleanName(event?.target?.value) : '');
        renderSuggestBar();
      });
      listen(el('manuscript-link-edit'), 'mousedown', event => event.preventDefault());
      listen(el('manuscript-link-edit'), 'click', () => openInsertPanel('link'));
      listen(el('manuscript-insert-apply'), 'click', () => applyInsertPanel());
      listen(el('manuscript-insert-remove'), 'click', () => { removeFromInsertPanel(); });
      listen(el('manuscript-insert-cancel'), 'click', () => { el('manuscript-insert-dialog').close(); editor.surface?.focus?.(); });
      listen(el(ids.figure), 'change', event => {
        const path = event?.target?.value;
        if (event?.target) event.target.value = '';
        if (!view.chapter || view.conflict || view.draftBusy) return;
        if (path) {
          if (editor.surface?.kind === 'prosemirror') openInsertPanel('figure', null, path);
          else insertFigure(path);
        }
      });
      listen(el(ids.linkMenu), 'mousedown', event => {
        const button = event?.target?.closest?.('[data-index]');
        if (!button) return;
        event.preventDefault?.();
        acceptLinkItem(linkMenu.items[Number(button.dataset.index)]);
      });
    }

    function dispose() {
      if (suggestTimer) { cancel(suggestTimer); suggestTimer = null; }
      for (const pane of allPanes()) {
        if (pane.surface) { pane.surface.destroy(); pane.surface = null; pane.text = ''; }
      }
    }

    const surfaceApi = {
      mountSurface, pushTextToSurface, replaceText, refreshLenses,
      toggleSuggesting, scheduleSuggestBar, renderSuggestBar, suggestName,
      scrollEditorToTop,
      openLinkMenu, closeLinkMenu, moveLinkMenu, acceptLinkItem, renderLinkMenu,
      renderFigures, insertFigure, openInsertPanel, applyInsertPanel,
      bindSurface: bind, disposeSurface: dispose,
    };
    Object.assign(hub, surfaceApi);
    return surfaceApi;
  }

  return Object.freeze({ create });
}));
