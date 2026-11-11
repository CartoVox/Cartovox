/* CartoVox manuscript editor kit.

   One classic-script bundle (see tools/atlas-editor/build.mjs) publishing `AtlasEditorKit`:
   ProseMirror with the prosemirror-markdown schema extended by a `wikilink`
   inline node, so `[[Harrowgate]]` and `[[lands/Mithiath (phys_0035)|Mithiath]]`
   survive the Markdown round trip exactly as Obsidian writes them instead of
   being escaped to `\[\[...\]\]`. The kit holds no Atlas behaviour beyond
   that node: autocomplete, panels and saving live in web/manuscript.js. */

import MarkdownIt from 'markdown-it';
import { Schema, Node, Fragment, Slice, DOMParser, DOMSerializer } from 'prosemirror-model';
import {
  EditorState, Plugin, PluginKey, Selection, TextSelection, NodeSelection, AllSelection,
  Transaction,
} from 'prosemirror-state';
import { EditorView, Decoration, DecorationSet } from 'prosemirror-view';
import {
  MarkdownParser, MarkdownSerializer, schema as markdownSchema,
  defaultMarkdownSerializer,
} from 'prosemirror-markdown';
import { keymap } from 'prosemirror-keymap';
import {
  baseKeymap, toggleMark, setBlockType, wrapIn, lift, chainCommands, exitCode,
  joinUp, joinDown, selectParentNode, createParagraphNear, splitBlock,
} from 'prosemirror-commands';
import { history, undo, redo, undoDepth, redoDepth } from 'prosemirror-history';
// Steps are what an undo history is made of; the manuscript keeps a chapter's
// between sessions as steps and replays them into a fresh history.
import { Step, Mapping } from 'prosemirror-transform';
import {
  inputRules, wrappingInputRule, textblockTypeInputRule, InputRule, undoInputRule,
} from 'prosemirror-inputrules';
import { splitListItem, liftListItem, sinkListItem, wrapInList } from 'prosemirror-schema-list';
import { dropCursor } from 'prosemirror-dropcursor';
import { gapCursor } from 'prosemirror-gapcursor';

// ---------------------------------------------------------------------
// Schema: prosemirror-markdown plus an inline, atomic wikilink node
// ---------------------------------------------------------------------

const WIKILINK_RE = /^\[\[([^\[\]\n]+?)\]\]/;

function splitWikilink(inner) {
  const bar = inner.indexOf('|');
  if (bar < 0) return { target: inner.trim(), alias: null };
  return { target: inner.slice(0, bar).trim(), alias: inner.slice(bar + 1).trim() || null };
}

function wikilinkLabel(attrs) {
  if (attrs.alias) return attrs.alias;
  const target = String(attrs.target || '');
  const slash = target.lastIndexOf('/');
  return slash >= 0 ? target.slice(slash + 1) : target;
}

const nodes = markdownSchema.spec.nodes.addBefore('image', 'wikilink', {
  inline: true,
  group: 'inline',
  atom: true,
  selectable: true,
  draggable: false,
  attrs: { target: { default: '' }, alias: { default: null } },
  toDOM(node) {
    return ['span', {
      class: 'manuscript-wikilink',
      'data-target': node.attrs.target,
      'data-alias': node.attrs.alias || '',
      contenteditable: 'false',
    }, wikilinkLabel(node.attrs)];
  },
  parseDOM: [{
    tag: 'span[data-target]',
    getAttrs(dom) {
      return { target: dom.getAttribute('data-target') || '',
               alias: dom.getAttribute('data-alias') || null };
    },
  }],
  leafText(node) {
    return `[[${node.attrs.target}${node.attrs.alias ? '|' + node.attrs.alias : ''}]]`;
  },
});

/* `![[sheet.png|caption]]`: Obsidian's embed. Atomic like the link; the app
   decides how to draw it (a map as an image, anything else as a chip). */
const nodesWithEmbed = nodes.addBefore('image', 'embed', {
  inline: true,
  group: 'inline',
  atom: true,
  selectable: true,
  draggable: true,
  attrs: { target: { default: '' }, alias: { default: null } },
  toDOM(node) {
    return ['span', {
      class: 'manuscript-embed',
      'data-embed-target': node.attrs.target,
      'data-embed-alias': node.attrs.alias || '',
      contenteditable: 'false',
    }, wikilinkLabel(node.attrs)];
  },
  parseDOM: [{
    tag: 'span[data-embed-target]',
    getAttrs(dom) {
      return { target: dom.getAttribute('data-embed-target') || '',
               alias: dom.getAttribute('data-embed-alias') || null };
    },
  }],
  leafText(node) {
    return `![[${node.attrs.target}${node.attrs.alias ? '|' + node.attrs.alias : ''}]]`;
  },
});

// What a suggestion carries into the page: its id, who made it and when, so
// the editor can say so on hover.
function suggestionData(suggest) {
  return { 'data-suggestion': suggest.id || '', 'data-suggestion-by': suggest.by || null,
           'data-suggestion-at': suggest.at || null };
}

// Paragraph styles an author picks by name; each is a class the editor,
// the Read view and the exports interpret.
export const PARAGRAPH_STYLES = ['plain', 'first', 'verse', 'letter', 'epigraph'];

// Layout hints remain harmless Markdown comments outside Atlas.
let layoutNodes = nodesWithEmbed;
for (const name of ['paragraph', 'heading']) {
  const original = layoutNodes.get(name);
  layoutNodes = layoutNodes.update(name, {
    ...original,
    attrs: { ...original.attrs, align: { default: null }, indent: { default: 0 }, style: { default: null },
             suggest: { default: null } },
    toDOM(node) {
      const attrs = { style: `text-align:${node.attrs.align || 'inherit'};margin-left:${node.attrs.indent * 2}em` };
      const classes = node.attrs.style ? [`ms-style-${node.attrs.style}`] : [];
      if (node.attrs.suggest) {
        classes.push('ms-suggest-break', `ms-suggest-break-${node.attrs.suggest.kind}`);
        Object.assign(attrs, suggestionData(node.attrs.suggest));
      }
      if (classes.length) attrs.class = classes.join(' ');
      return [name === 'heading' ? 'h' + node.attrs.level : 'p', attrs, 0];
    },
    parseDOM: original.parseDOM.map(rule => ({ ...rule, getAttrs(dom) {
      const previous = typeof rule.getAttrs === 'function' ? rule.getAttrs(dom) : rule.attrs || {};
      const styled = /(?:^|\s)ms-style-([a-z]+)/.exec(dom.className || '');
      return { ...previous, align: ['left','center','right','justify'].includes(dom.style.textAlign) ? dom.style.textAlign : null,
        indent: Math.min(4, Math.max(0, Math.round(parseFloat(dom.style.marginLeft) / 2) || 0)),
        style: styled && PARAGRAPH_STYLES.includes(styled[1]) ? styled[1] : null };
    } })),
  });
}
// A list can be a suggestion too: Suggest mode marks a list it wrapped
// (`<!-- atlas:list ins id=… -->` on the line before it).
for (const name of ['bullet_list', 'ordered_list']) {
  const original = layoutNodes.get(name);
  layoutNodes = layoutNodes.update(name, {
    ...original,
    attrs: { ...original.attrs, suggest: { default: null } },
    toDOM(node) {
      const [tag, attrs, hole] = original.toDOM(node);
      if (!node.attrs.suggest) return [tag, attrs, hole];
      return [tag, { ...attrs, class: `ms-suggest-list ms-suggest-list-${node.attrs.suggest.kind}`,
                     ...suggestionData(node.attrs.suggest) }, hole];
    },
  });
}
layoutNodes = layoutNodes.addBefore('horizontal_rule', 'page_break', {
  group: 'block', atom: true, selectable: true,
  toDOM: () => ['div', { class: 'manuscript-page-break', 'data-page-break': '', contenteditable: 'false' }, 'Page break'],
  parseDOM: [{ tag: '[data-page-break]' }],
});
// A scene starts at `<!-- atlas:scene id=s3 -->` on its own line. The id is
// the key for the scene's metadata in manuscript.json; the marker itself
// carries nothing else so the Markdown stays readable anywhere.
layoutNodes = layoutNodes.addBefore('horizontal_rule', 'scene_break', {
  group: 'block', atom: true, selectable: true, draggable: true,
  attrs: { id: { default: '' } },
  toDOM: node => ['div', { class: 'manuscript-scene-break', 'data-scene-id': node.attrs.id, contenteditable: 'false' }, 'Scene'],
  parseDOM: [{ tag: '[data-scene-id]', getAttrs: dom => ({ id: dom.getAttribute('data-scene-id') || '' }) }],
});
// A private note on a stretch of prose: `<!-- atlas:note id=n1 -->…<!-- /atlas:note -->`.
// The note's text lives in manuscript.json; the mark only anchors it.
const marksWithNote = markdownSchema.spec.marks.addToEnd('note', {
  attrs: { id: { default: '' } },
  inclusive: false,
  parseDOM: [{ tag: 'span[data-note-id]', getAttrs: dom => ({ id: dom.getAttribute('data-note-id') || '' }) }],
  toDOM: mark => ['span', { class: 'manuscript-note', 'data-note-id': mark.attrs.id }, 0],
});
// Suggestions (tracked changes): `<!-- atlas:ins id=s1 -->…<!-- /atlas:ins -->`
// is proposed text, `<!-- atlas:del id=s2 -->…<!-- /atlas:del -->` text proposed
// for removal. They are the outermost marks, so an accepted or rejected
// suggestion never leaves an emphasis marker behind, and they keep their
// own edge spaces: a space is part of what was typed or struck.
// Each carries who suggested it (`by="…"`) and when (`at=2026-11-11T14:30Z`).
function suggestionSpec(name, tag) {
  return {
    attrs: { id: { default: '' }, by: { default: '' }, at: { default: '' } },
    inclusive: false,
    excludes: 'suggest_ins suggest_del',
    parseDOM: [{ tag: `${tag}[data-suggestion]`, getAttrs: dom => ({ id: dom.getAttribute('data-suggestion') || '',
      by: dom.getAttribute('data-suggestion-by') || '', at: dom.getAttribute('data-suggestion-at') || '' }) }],
    toDOM: mark => [tag, { class: `ms-suggest ms-suggest-${name}`, ...suggestionData(mark.attrs) }, 0],
  };
}
const marksWithSuggestions = marksWithNote
  .addToStart('suggest_del', suggestionSpec('del', 'del'))
  .addToStart('suggest_ins', suggestionSpec('ins', 'ins'));
export const schema = new Schema({ nodes: layoutNodes, marks: marksWithSuggestions });

// ---------------------------------------------------------------------
// Markdown parsing: a markdown-it inline rule for [[...]]
// ---------------------------------------------------------------------

function wikilinkRule(state, silent) {
  if (state.src.charCodeAt(state.pos) !== 0x5B /* [ */) return false;
  if (state.src.charCodeAt(state.pos + 1) !== 0x5B) return false;
  const match = WIKILINK_RE.exec(state.src.slice(state.pos));
  if (!match) return false;
  if (!silent) {
    const token = state.push('wikilink', '', 0);
    token.meta = splitWikilink(match[1]);
    token.content = match[0];
  }
  state.pos += match[0].length;
  return true;
}

function embedRule(state, silent) {
  if (state.src.charCodeAt(state.pos) !== 0x21 /* ! */) return false;
  if (state.src.charCodeAt(state.pos + 1) !== 0x5B || state.src.charCodeAt(state.pos + 2) !== 0x5B) return false;
  const match = WIKILINK_RE.exec(state.src.slice(state.pos + 1));
  if (!match) return false;
  if (!silent) {
    const token = state.push('atlas_embed', '', 0);
    token.meta = splitWikilink(match[1]);
    token.content = '!' + match[0];
  }
  state.pos += match[0].length + 1;
  return true;
}

export const markdownIt = new MarkdownIt('commonmark', { html: false, typographer: false });
markdownIt.block.ruler.before('paragraph', 'atlas_layout', (state, start, end, silent) => {
  const line = state.src.slice(state.bMarks[start] + state.tShift[start], state.eMarks[start]).trim();
  const match = /^<!-- atlas:(pagebreak|scene id=([A-Za-z0-9_-]{1,40})|layout align=(left|center|right|justify|inherit) indent=([0-4])(?: style=(plain|first|verse|letter|epigraph))?) -->$/.exec(line);
  if (!match) return false;
  if (!silent) {
    const kind = match[1] === 'pagebreak' ? 'atlas_pagebreak' : match[2] ? 'atlas_scene' : 'atlas_layout';
    const token = state.push(kind, '', 0);
    token.meta = { align: match[3] === 'inherit' ? null : match[3], indent: Number(match[4] || 0), id: match[2] || '',
                   style: match[5] && match[5] !== 'plain' ? match[5] : null };
    token.map = [start, start + 1];
    state.line = start + 1;
  }
  return true;
});
// A suggested paragraph break (`<!-- atlas:break ins id=… -->`: Enter in
// Suggest mode; `del`: a join proposed) or list (`<!-- atlas:list ins … -->`)
// on the line before the block it belongs to.
const SUGGEST_ATTRS = '(?: by="([^"<>\\n]{0,60})")?(?: at=([0-9TZ:.-]{1,24}))?';
const SUGGEST_HINT_RE = new RegExp(`^<!-- atlas:(break|list) (ins|del) id=([A-Za-z0-9_-]{1,40})${SUGGEST_ATTRS} -->$`);
markdownIt.block.ruler.before('paragraph', 'atlas_suggest_hint', (state, start, end, silent) => {
  const line = state.src.slice(state.bMarks[start] + state.tShift[start], state.eMarks[start]).trim();
  const match = SUGGEST_HINT_RE.exec(line);
  if (!match) return false;
  if (!silent) {
    const token = state.push('atlas_layout', '', 0);
    token.meta = { suggest: { kind: match[2], id: match[3], by: match[4] || '', at: match[5] || '' } };
    token.hint = match[1];
    token.map = [start, start + 1];
    state.line = start + 1;
  }
  return true;
});
// markdown-it 15 leaves `reference_definition` tokens in the stream until
// `strip_references`; run after it so a hint still reaches the paragraph
// that follows a `[label]: url` line. Hints on consecutive lines all reach
// the block after them: a break hint for a paragraph or heading, a list
// hint for a list.
const HINTED = { paragraph_open: 'break', heading_open: 'break', bullet_list_open: 'list', ordered_list_open: 'list' };
markdownIt.core.ruler.after('strip_references', 'atlas_layout_attrs', state => {
  let pending = [];
  state.tokens = state.tokens.filter(token => {
    if (token.type === 'atlas_layout') {
      pending.push(token);
      return false;
    }
    if (pending.length && HINTED[token.type]) {
      for (const hint of pending) {
        if ((hint.hint || 'break') === HINTED[token.type]) token.meta = { ...(token.meta || {}), ...hint.meta };
      }
    }
    pending = [];
    return true;
  });
});
const NOTE_OPEN_RE = /^<!-- atlas:note id=([A-Za-z0-9_-]{1,40}) -->/;
const NOTE_CLOSE_RE = /^<!-- \/atlas:note -->/;
function noteRule(state, silent) {
  if (state.src.charCodeAt(state.pos) !== 0x3C /* < */) return false;
  const rest = state.src.slice(state.pos);
  const open = NOTE_OPEN_RE.exec(rest);
  if (open) {
    if (!silent) {
      const token = state.push('atlas_note_open', 'span', 1);
      token.meta = { id: open[1] };
    }
    state.pos += open[0].length;
    return true;
  }
  const close = NOTE_CLOSE_RE.exec(rest);
  if (close) {
    if (!silent) state.push('atlas_note_close', 'span', -1);
    state.pos += close[0].length;
    return true;
  }
  return false;
}
const SUGGESTION_OPEN_RE = new RegExp(`^<!-- atlas:(ins|del) id=([A-Za-z0-9_-]{1,40})${SUGGEST_ATTRS} -->`);
const SUGGESTION_CLOSE_RE = /^<!-- \/atlas:(ins|del) -->/;
function suggestionRule(state, silent) {
  if (state.src.charCodeAt(state.pos) !== 0x3C /* < */) return false;
  const rest = state.src.slice(state.pos);
  const open = SUGGESTION_OPEN_RE.exec(rest);
  if (open) {
    if (!silent) {
      const token = state.push(`atlas_${open[1]}_open`, open[1], 1);
      token.meta = { id: open[2], by: open[3] || '', at: open[4] || '' };
    }
    state.pos += open[0].length;
    return true;
  }
  const close = SUGGESTION_CLOSE_RE.exec(rest);
  if (close) {
    if (!silent) state.push(`atlas_${close[1]}_close`, close[1], -1);
    state.pos += close[0].length;
    return true;
  }
  return false;
}
markdownIt.inline.ruler.before('link', 'atlas_suggestion', suggestionRule);
markdownIt.inline.ruler.before('link', 'atlas_note', noteRule);
markdownIt.inline.ruler.before('link', 'atlas_embed', embedRule);
markdownIt.inline.ruler.before('link', 'wikilink', wikilinkRule);

function listIsTight(tokens, i) {
  while (++i < tokens.length) {
    if (tokens[i].type !== 'list_item_open') return tokens[i].hidden;
  }
  return false;
}

export const parser = new MarkdownParser(schema, markdownIt, {
  blockquote: { block: 'blockquote' },
  paragraph: { block: 'paragraph', getAttrs: tok => tok.meta || {} },
  atlas_note: { mark: 'note', getAttrs: tok => ({ id: (tok.meta && tok.meta.id) || '' }) },
  atlas_ins: { mark: 'suggest_ins', getAttrs: tok => ({ ...tok.meta }) },
  atlas_del: { mark: 'suggest_del', getAttrs: tok => ({ ...tok.meta }) },
  atlas_pagebreak: { node: 'page_break' },
  atlas_scene: { node: 'scene_break', getAttrs: tok => ({ id: tok.meta.id }) },
  list_item: { block: 'list_item' },
  bullet_list: { block: 'bullet_list', getAttrs: (tok, tokens, i) => ({
    tight: listIsTight(tokens, i), suggest: tok.meta?.suggest || null }) },
  ordered_list: { block: 'ordered_list', getAttrs: (tok, tokens, i) => ({
    order: +tok.attrGet('start') || 1, tight: listIsTight(tokens, i), suggest: tok.meta?.suggest || null }) },
  heading: { block: 'heading', getAttrs: tok => ({ level: +tok.tag.slice(1), ...tok.meta }) },
  code_block: { block: 'code_block', noCloseToken: true },
  fence: { block: 'code_block', getAttrs: tok => ({ params: tok.info || '' }), noCloseToken: true },
  hr: { node: 'horizontal_rule' },
  image: { node: 'image', getAttrs: tok => ({
    src: tok.attrGet('src'), title: tok.attrGet('title') || null,
    alt: (tok.children && tok.children[0] && tok.children[0].content) || null }) },
  hardbreak: { node: 'hard_break' },
  wikilink: { node: 'wikilink', getAttrs: tok => ({ target: tok.meta.target, alias: tok.meta.alias }) },
  atlas_embed: { node: 'embed', getAttrs: tok => ({ target: tok.meta.target, alias: tok.meta.alias }) },
  em: { mark: 'em' },
  strong: { mark: 'strong' },
  link: { mark: 'link', getAttrs: tok => ({ href: tok.attrGet('href'), title: tok.attrGet('title') || null }) },
  code_inline: { mark: 'code', noCloseToken: true },
});

// ---------------------------------------------------------------------
// Markdown serialising
// ---------------------------------------------------------------------

function suggestionAttrs(attrs) {
  return `id=${attrs.id}${attrs.by ? ` by="${attrs.by}"` : ''}${attrs.at ? ` at=${attrs.at}` : ''}`;
}

function suggestHint(state, node, hint) {
  const suggest = node.attrs.suggest;
  if (suggest) state.write(`<!-- atlas:${hint} ${suggest.kind} ${suggestionAttrs(suggest)} -->\n`);
}

function layoutHint(state, node) {
  suggestHint(state, node, 'break');
  if (node.attrs.align || node.attrs.indent || node.attrs.style) {
    state.write(`<!-- atlas:layout align=${node.attrs.align || 'inherit'} indent=${node.attrs.indent || 0}${node.attrs.style ? ' style=' + node.attrs.style : ''} -->\n`);
  }
}

// Two lists side by side (an item taken out of a list in Suggest mode
// leaves one) would read back as one; Markdown starts a new list when the
// bullet or the number's delimiter changes, so every other list in a run
// of the same kind uses the other one.
function listRun(node, parent, index) {
  let run = 0;
  while (parent && index - run > 0 && parent.child(index - run - 1).type === node.type) run += 1;
  return run % 2;
}

export const serializer = new MarkdownSerializer({
  ...defaultMarkdownSerializer.nodes,
  page_break(state, node) { state.write('<!-- atlas:pagebreak -->'); state.closeBlock(node); },
  scene_break(state, node) { state.write(`<!-- atlas:scene id=${node.attrs.id} -->`); state.closeBlock(node); },
  paragraph(state, node) { layoutHint(state, node); defaultMarkdownSerializer.nodes.paragraph(state, node); },
  heading(state, node) { layoutHint(state, node); defaultMarkdownSerializer.nodes.heading(state, node); },
  bullet_list(state, node, parent, index) {
    suggestHint(state, node, 'list');
    const bullet = listRun(node, parent, index) ? '-' : '*';
    state.renderList(node, '  ', () => `${bullet} `);
  },
  ordered_list(state, node, parent, index) {
    suggestHint(state, node, 'list');
    const delimiter = listRun(node, parent, index) ? ')' : '.';
    const start = node.attrs.order ?? 1;
    const width = String(start + node.childCount - 1).length;
    state.renderList(node, state.repeat(' ', width + 2), i => {
      const number = String(start + i);
      return state.repeat(' ', width - number.length) + number + delimiter + ' ';
    });
  },
  wikilink(state, node) {
    state.write(`[[${node.attrs.target}${node.attrs.alias ? '|' + node.attrs.alias : ''}]]`);
  },
  embed(state, node) {
    state.write(`![[${node.attrs.target}${node.attrs.alias ? '|' + node.attrs.alias : ''}]]`);
  },
}, {
  ...defaultMarkdownSerializer.marks,
  note: {
    open: (_state, mark) => `<!-- atlas:note id=${mark.attrs.id} -->`,
    close: '<!-- /atlas:note -->',
    mixable: true, expelEnclosingWhitespace: true,
  },
  suggest_ins: {
    open: (_state, mark) => `<!-- atlas:ins ${suggestionAttrs(mark.attrs)} -->`,
    close: '<!-- /atlas:ins -->',
    mixable: true,
  },
  suggest_del: {
    open: (_state, mark) => `<!-- atlas:del ${suggestionAttrs(mark.attrs)} -->`,
    close: '<!-- /atlas:del -->',
    mixable: true,
  },
});

export function parseMarkdown(markdown) {
  return parser.parse(String(markdown || ''));
}

export function serializeMarkdown(doc) {
  return serializer.serialize(doc, { tightLists: true });
}

export function wikilinkNode(target, alias = null) {
  return schema.nodes.wikilink.create({ target: String(target || ''), alias: alias || null });
}

export function embedNode(target, alias = null) {
  return schema.nodes.embed.create({ target: String(target || ''), alias: alias || null });
}

export function sceneBreakNode(id) {
  return schema.nodes.scene_break.create({ id: String(id || '') });
}

export function noteMark(id) {
  return schema.marks.note.create({ id: String(id || '') });
}

export function suggestionMark(kind, id, by = '', at = '') {
  return schema.marks[kind === 'del' ? 'suggest_del' : 'suggest_ins'].create({
    id: String(id || ''), by: String(by || ''), at: String(at || '') });
}

export const VERSION = 7;

export {
  MarkdownIt, Schema, Node, Fragment, Slice, DOMParser, DOMSerializer,
  EditorState, Plugin, PluginKey, Selection, TextSelection, NodeSelection, AllSelection, Transaction,
  EditorView, Decoration, DecorationSet,
  MarkdownParser, MarkdownSerializer,
  keymap, baseKeymap, toggleMark, setBlockType, wrapIn, lift, chainCommands, exitCode,
  joinUp, joinDown, selectParentNode, createParagraphNear, splitBlock,
  history, undo, redo, undoDepth, redoDepth, Step, Mapping,
  inputRules, wrappingInputRule, textblockTypeInputRule, InputRule, undoInputRule,
  splitListItem, liftListItem, sinkListItem, wrapInList,
  dropCursor, gapCursor,
  splitWikilink, wikilinkLabel, WIKILINK_RE,
};
