"""One line of Markdown read the way CartoVox's own editor writes it.

The Write tab keeps a chapter as Markdown and puts a backslash before a
character that would otherwise mean something: ``5 \\* 3``, ``\\[sic\\]``,
``1\\. not a list``. It writes bold italic as ``***both***``, a line break
inside a paragraph as a backslash at the line's end, and lets emphasis run
across a link. Every export (Word, RTF, web page, e-book) reads a line
through :func:`pieces`, so what leaves CartoVox is what the author saw, with
no stray asterisk or backslash and never a badly nested tag.

The rules are CommonMark's for emphasis, escapes, code, and links.
"""
from __future__ import annotations

import html
import itertools
import re
import string
import unicodedata
from typing import Any, Collection, List, NamedTuple, Tuple

#: A line break inside a paragraph, once :func:`join_breaks` has read it: one
#: private character, so a line stays one line for the block readers.
BREAK = "\ue00a"
_PUNCTUATION = frozenset(string.punctuation)
_BREAK_RE = re.compile(r"(?<!\\)((?:\\\\)*)(?:\\|(?<! ) {2,})\n[ \t]*(?:>[ \t]?)*(?=\S)")
_LINK_RE = re.compile(
    r"\[((?:\\.|[^\[\]\\])+)\]\(<?((?:https?://|mailto:)(?:\\.|[^\s()<>\\]|\([^\s()]*\))*)>?"
    r"(?:\s+\"(?:\\.|[^\"\\])*\")?\)")
_AUTOLINK_RE = re.compile(r"<((?:https?://|mailto:)[^\s<>]*)>")
_NOTE_RE = re.compile(r"\[\^([^\]\s]+)\]")
_UNESCAPE_RE = re.compile(r"\\([!-/:-@\[-`{-~])")


class Piece(NamedTuple):
    """A stretch of one line with one formatting. ``at`` is where each of
    its characters stands in the Markdown."""
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    href: str = ""
    note: str = ""
    at: Tuple[int, ...] = ()


class _Node:
    __slots__ = ("text", "at", "code", "href", "note", "bold", "italic", "mark", "opens", "closes", "size")

    def __init__(self, text: str, at: List[int], **kinds: Any) -> None:
        self.text, self.at = text, at
        self.code, self.href, self.note = kinds.get("code", False), kinds.get("href", ""), kinds.get("note", "")
        self.bold, self.italic = kinds.get("bold", False), kinds.get("italic", False)
        self.mark, self.opens, self.closes, self.size = "", False, False, 0


def join_breaks(markdown: str) -> str:
    """The Markdown with each hard line break as one :data:`BREAK`."""
    text = str(markdown or "").replace("\r\n", "\n").replace(BREAK, "")
    # Code keeps its lines, and any backslash at the end of one.
    parts = re.split(r"(^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\2[`~]*[ \t]*$|\Z))", text, flags=re.M | re.S)
    return "".join("" if index % 3 == 2 else part if index % 3 else _BREAK_RE.sub(
        lambda match: match[1] + BREAK, part) for index, part in enumerate(parts))


def unescape(text: str) -> str:
    """Plain words from a line of Markdown whose marks do not matter."""
    return _UNESCAPE_RE.sub(r"\1", str(text or ""))


def _is_punctuation(character: str) -> bool:
    return character in _PUNCTUATION or unicodedata.category(character)[0] in "PS"


def _run_node(text: str, start: int, end: int) -> _Node:
    before = text[start - 1] if start else " "
    after = text[end] if end < len(text) else " "
    space_before, space_after = before.isspace() or before == BREAK, after.isspace() or after == BREAK
    left = not space_after and (not _is_punctuation(after) or space_before or _is_punctuation(before))
    right = not space_before and (not _is_punctuation(before) or space_after or _is_punctuation(after))
    node = _Node(text[start:end], list(range(start, end)))
    node.mark, node.size = text[start], end - start
    if node.mark == "*":
        node.opens, node.closes = left, right
    else:
        node.opens = left and (not right or _is_punctuation(before))
        node.closes = right and (not left or _is_punctuation(after))
    return node


def _emphasise(nodes: List[_Node]) -> None:
    """CommonMark's pairing of ``*`` and ``_`` runs, as flags on the nodes
    between each pair; the marks that pair are taken out of their runs."""
    index = 0
    # Where to stop looking, for a closer like one that found no opener.
    floors: dict = {}
    while index < len(nodes):
        closer = nodes[index]
        if not (closer.mark and closer.closes and closer.text):
            index += 1
            continue
        kind = closer.mark, closer.opens, closer.size % 3
        for back in range(index - 1, floors.get(kind, -1), -1):
            opener = nodes[back]
            if (opener.mark == closer.mark and opener.opens and opener.text
                    and not ((opener.closes or closer.opens) and (opener.size + closer.size) % 3 == 0
                             and (opener.size % 3 or closer.size % 3))):
                break
        else:
            floors[kind] = index - 1
            index += 1
            continue
        used = 2 if len(opener.text) > 1 and len(closer.text) > 1 else 1
        for node in nodes[back + 1:index]:
            node.opens = node.closes = False
            if used == 2:
                node.bold = True
            else:
                node.italic = True
        opener.text, opener.at = opener.text[:-used], opener.at[:-used]
        closer.text, closer.at = closer.text[used:], closer.at[used:]


def pieces(text: str, *, links: bool = False, notes: Collection[str] = ()) -> List[Piece]:
    """A line as formatted pieces. With ``links`` a web or mail link is its
    label carrying ``href``; without, it stays as typed. A footnote mark whose
    name is in ``notes`` is a piece of its own; any other stays as typed."""
    text = str(text or "")
    nodes: List[_Node] = []
    plain, at = [], []

    def flush() -> None:
        if plain:
            nodes.append(_Node("".join(plain), at[:]))
            plain.clear()
            at.clear()

    index = 0
    while index < len(text):
        character = text[index]
        if character == "\\" and index + 1 < len(text) and text[index + 1] in _PUNCTUATION:
            plain.append(text[index + 1])
            at.append(index + 1)
            index += 2
            continue
        if character in "*_":
            end = index
            while end < len(text) and text[end] == character:
                end += 1
            flush()
            nodes.append(_run_node(text, index, end))
            index = end
            continue
        if character == "`":
            end = index
            while end < len(text) and text[end] == "`":
                end += 1
            ticks = text[index:end]
            close = re.compile(r"(?<!`)" + ticks + r"(?!`)").search(text, end)
            if close:
                inner = list(range(end, close.start()))
                body = text[end:close.start()]
                if len(body) > 2 and body[0] == body[-1] == " " and body.strip():
                    body, inner = body[1:-1], inner[1:-1]
                flush()
                nodes.append(_Node(body, inner, code=True))
                index = close.end()
                continue
            plain.extend(ticks)
            at.extend(range(index, end))
            index = end
            continue
        if character == "[":
            note = _NOTE_RE.match(text, index)
            if note and note[1] in notes:
                flush()
                nodes.append(_Node(note[0], list(range(note.start(), note.end())), note=note[1]))
                index = note.end()
                continue
        if character in "[<":
            link = (_LINK_RE if character == "[" else _AUTOLINK_RE).match(text, index)
            if link:
                flush()
                if not links:
                    nodes.append(_Node(link[0], list(range(link.start(), link.end()))))
                elif character == "<":
                    nodes.append(_Node(link[1], list(range(link.start(1), link.end(1))), href=link[1]))
                else:
                    for part in pieces(link[1]):
                        nodes.append(_Node(part.text, [link.start(1) + spot for spot in part.at], code=part.code,
                                           bold=part.bold, italic=part.italic, href=unescape(link[2])))
                index = link.end()
                continue
        plain.append(character)
        at.append(index)
        index += 1
    flush()
    _emphasise(nodes)
    runs: List[Tuple[tuple, List[str], List[int]]] = []
    for node in nodes:
        if not node.text:
            continue
        kind = node.bold, node.italic, node.code, node.href, node.note
        if runs and not node.note and runs[-1][0] == kind:
            runs[-1][1].append(node.text)
            runs[-1][2].extend(node.at)
        else:
            runs.append((kind, [node.text], list(node.at)))
    return [Piece("".join(words), *kind, tuple(spots)) for kind, words, spots in runs]


def html_line(text: str, notes: Collection[str] = (), reference: Any = None) -> str:
    """A line as well-formed XHTML: emphasis, code, links and line breaks,
    everything else escaped. ``reference`` writes a footnote's mark."""
    def wrap(rows: List[Piece], tags: Tuple[Tuple[str, str], ...]) -> str:
        if not tags:
            return "".join(reference(row.note) if row.note else
                           html.escape(row.text, quote=False).replace(BREAK, "<br/>") for row in rows)
        (field, tag), rest = tags[0], tags[1:]
        out = []
        for value, group in itertools.groupby(rows, key=lambda row: getattr(row, field)):
            inner = wrap(list(group), rest)
            opening = f'a href="{html.escape(value, quote=True)}"' if value and tag == "a" else tag
            out.append(f"<{opening}>{inner}</{tag}>" if value else inner)
        return "".join(out)

    return wrap(pieces(text, links=True, notes=notes),
                (("href", "a"), ("bold", "strong"), ("italic", "em"), ("code", "code")))


def plain_text(text: str) -> str:
    """The words of a line, without its marks."""
    return "".join(piece.text for piece in pieces(text, links=True)).replace(BREAK, "\n")


def escape(text: str, *, words: bool = False) -> str:
    """Words from another program as Markdown that reads back as the same
    words. A line of ornament (``* * *``) is left as the scene break it is,
    unless ``words`` says it is part of a line that has some."""
    if not any(character in text for character in "\\*_`[<"):
        return text
    lines = []
    for line in text.split("\n"):
        if words or any(character.isalnum() for character in line):
            line = re.sub(r"[\\*`]|(?<![^\W_])_|_(?![^\W_])|<(?=(?:https?://|mailto:)[^\s<>]*>)|\[(?=[^\[\]]*\]\()", lambda match: "\\" + match[0], line)
        lines.append(line)
    return "\n".join(lines)
