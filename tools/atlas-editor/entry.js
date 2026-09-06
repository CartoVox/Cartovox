/* Atlas Studio manuscript editor kit.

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

// Layout hints remain harmless Markdown comments outside Atlas.
let layoutNodes = nodesWithEmbed;
for (const name of ['paragraph', 'heading']) {
  const original = layoutNodes.get(name);
  layoutNodes = layoutNodes.update(name, {
    ...original,
    attrs: { ...original.attrs, align: { default: null }, indent: { default: 0 } },
    toDOM(node) {
      return [name === 'heading' ? 'h' + node.attrs.level : 'p', {
        style: `text-align:${node.attrs.align || 'inherit'};margin-left:${node.attrs.indent * 2}em`,
      }, 0];
    },
    parseDOM: original.parseDOM.map(rule => ({ ...rule, getAttrs(dom) {
      const previous = typeof rule.getAttrs === 'function' ? rule.getAttrs(dom) : rule.attrs || {};
      return { ...previous, align: ['left','center','right','justify'].includes(dom.style.textAlign) ? dom.style.textAlign : null,
        indent: Math.min(4, Math.max(0, Math.round(parseFloat(dom.style.marginLeft) / 2) || 0)) };
    } })),
  });
}
layoutNodes = layoutNodes.addBefore('horizontal_rule', 'page_break', {
  group: 'block', atom: true, selectable: true,
  toDOM: () => ['div', { class: 'manuscript-page-break', 'data-page-break': '', contenteditable: 'false' }, 'Page break'],
  parseDOM: [{ tag: '[data-page-break]' }],
});
export const schema = new Schema({ nodes: layoutNodes, marks: markdownSchema.spec.marks });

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

export const markdownIt = MarkdownIt('commonmark', { html: false, typographer: false });
markdownIt.block.ruler.before('paragraph', 'atlas_layout', (state, start, end, silent) => {
  const line = state.src.slice(state.bMarks[start] + state.tShift[start], state.eMarks[start]).trim();
  const match = /^<!-- atlas:(pagebreak|layout align=(left|center|right|justify|inherit) indent=([0-4])) -->$/.exec(line);
  if (!match) return false;
  if (!silent) {
    const token = state.push(match[1] === 'pagebreak' ? 'atlas_pagebreak' : 'atlas_layout', '', 0);
    token.meta = { align: match[2] === 'inherit' ? null : match[2], indent: Number(match[3] || 0) };
    token.map = [start, start + 1];
    state.line = start + 1;
  }
  return true;
});
markdownIt.core.ruler.after('block', 'atlas_layout_attrs', state => {
  state.tokens = state.tokens.filter((token, index, tokens) => {
    if (token.type !== 'atlas_layout') return true;
    const next = tokens[index + 1];
    if (next && ['paragraph_open', 'heading_open'].includes(next.type)) next.meta = token.meta;
    return false;
  });
});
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
  atlas_pagebreak: { node: 'page_break' },
  list_item: { block: 'list_item' },
  bullet_list: { block: 'bullet_list', getAttrs: (_, tokens, i) => ({ tight: listIsTight(tokens, i) }) },
  ordered_list: { block: 'ordered_list', getAttrs: (tok, tokens, i) => ({
    order: +tok.attrGet('start') || 1, tight: listIsTight(tokens, i) }) },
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

function layoutHint(state, node) {
  if (node.attrs.align || node.attrs.indent) {
    state.write(`<!-- atlas:layout align=${node.attrs.align || 'inherit'} indent=${node.attrs.indent || 0} -->\n`);
  }
}

export const serializer = new MarkdownSerializer({
  ...defaultMarkdownSerializer.nodes,
  page_break(state, node) { state.write('<!-- atlas:pagebreak -->'); state.closeBlock(node); },
  paragraph(state, node) { layoutHint(state, node); defaultMarkdownSerializer.nodes.paragraph(state, node); },
  heading(state, node) { layoutHint(state, node); defaultMarkdownSerializer.nodes.heading(state, node); },
  wikilink(state, node) {
    state.write(`[[${node.attrs.target}${node.attrs.alias ? '|' + node.attrs.alias : ''}]]`);
  },
  embed(state, node) {
    state.write(`![[${node.attrs.target}${node.attrs.alias ? '|' + node.attrs.alias : ''}]]`);
  },
}, defaultMarkdownSerializer.marks);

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

export const VERSION = 3;

export {
  MarkdownIt, Schema, Node, Fragment, Slice, DOMParser, DOMSerializer,
  EditorState, Plugin, PluginKey, Selection, TextSelection, NodeSelection, AllSelection, Transaction,
  EditorView, Decoration, DecorationSet,
  MarkdownParser, MarkdownSerializer,
  keymap, baseKeymap, toggleMark, setBlockType, wrapIn, lift, chainCommands, exitCode,
  joinUp, joinDown, selectParentNode, createParagraphNear, splitBlock,
  history, undo, redo, undoDepth, redoDepth,
  inputRules, wrappingInputRule, textblockTypeInputRule, InputRule, undoInputRule,
  splitListItem, liftListItem, sinkListItem, wrapInList,
  dropCursor, gapCursor,
  splitWikilink, wikilinkLabel, WIKILINK_RE,
};
