"""Suggestions (tracked changes) saved in a chapter's Markdown.

The editor's Suggest mode (web/manuscript-suggest.js, which this mirrors)
writes proposed text as ``<!-- atlas:ins id=… by="…" at=… -->…<!-- /atlas:ins -->``
and text proposed for removal as ``<!-- atlas:del … -->…<!-- /atlas:del -->``.
Structure goes on the line before the block it belongs to: a proposed
paragraph break is ``<!-- atlas:break ins … -->`` (``del``: a proposed join)
and a proposed list ``<!-- atlas:list ins … -->``.

Until the author accepts them they are proposals, so every export reads the
chapter as it was written; word counts, Insights and Checks read the settled
text (neither side of a suggestion) and count proposed words apart.
"""
from __future__ import annotations

import re

_ID = r"[A-Za-z0-9_-]{1,40}"
_ATTRS = r'(?: by="[^"<>\n]{0,60}")?(?: at=[0-9TZ:.-]{1,24})?'
_LIST_MARKER = r"(?:[-*+]|\d+[.)])"
SUGGESTION_RE = re.compile(
    rf"<!-- atlas:(ins|del) id=({_ID}){_ATTRS} -->(.*?)<!-- /atlas:\1 -->", re.S)
_OPEN_RE = re.compile(rf"<!-- atlas:(?:(?:break|list) )?(?:ins|del) id=({_ID})")


def _join_re(kind: str) -> re.Pattern[str]:
    """A proposed break taken away: the two blocks run together (a pasted
    list's first item into the paragraph before, its list hint too)."""
    return re.compile(
        rf"[ \t]*\n(?:[ \t>]*\n)*(?:[ \t>]*<!-- atlas:list {kind} id={_ID}{_ATTRS} -->[ \t]*\n)?"
        rf"[ \t>]*(?:{_LIST_MARKER}[ \t]+)?<!-- atlas:break {kind} id={_ID}{_ATTRS} -->[ \t]*\n"
        rf"(?:[ \t>]*<!-- atlas:layout [^>\n]*-->[ \t]*\n)?[ \t>]*")


def _empty_re(kind: str) -> re.Pattern[str]:
    """An empty paragraph whose break is taken away, with its hint; the
    blank line around it stays, so the blocks either side stay apart."""
    return re.compile(
        rf"\n[ \t>]*(?:{_LIST_MARKER}[ \t]+)?<!-- atlas:break {kind} id={_ID}{_ATTRS} -->[ \t]*(?=\n[ \t>]*\n|\n?\Z)")


def _hint_re(hint: str, kind: str) -> re.Pattern[str]:
    """A block hint dropped, the block it stood on kept."""
    return re.compile(rf"<!-- atlas:{hint} {kind} id={_ID}{_ATTRS} -->[ \t]*(?:\n[ \t>]*|$)")


def _unwrap_lists(text: str, kind: str) -> str:
    """The lists after a ``kind`` list hint, unwrapped into their paragraphs;
    a list right after it (another bullet or delimiter) is left alone."""
    hint_re = re.compile(rf"^([ \t>]*)<!-- atlas:list {kind} id={_ID}{_ATTRS} -->[ \t]*$")
    marker_re = re.compile(rf"^{_LIST_MARKER}(?:[ \t]+|$)")
    lines = text.split("\n")
    out: list[str] = []
    index = 0
    while index < len(lines):
        hint = hint_re.match(lines[index])
        if not hint:
            out.append(lines[index])
            index += 1
            continue
        prefix = hint[1]
        width = items = 0
        kept = ""
        while index + 1 < len(lines):
            line = lines[index + 1]
            blank = not re.sub(r"[ \t>]", "", line)
            rest = line[len(prefix):] if line.startswith(prefix) else None
            marker = marker_re.match(rest) if rest is not None else None
            # A new bullet or delimiter starts the next list, which stays.
            sort = marker[0].strip()[-1:] if marker else ""
            if marker and items and sort != kept:
                break
            if marker:
                kept = sort
                if items and out and re.sub(r"[ \t>]", "", out[-1]):
                    out.append(prefix.rstrip())
                width = len(marker[0])
                out.append(prefix + rest[width:])
                items += 1
            elif blank:
                out.append(line)
            elif rest is not None and rest.startswith(" ") and items:
                lead = len(rest) - len(rest.lstrip(" "))
                out.append(prefix + rest[min(lead, width):])
            else:
                break
            index += 1
        index += 1
    return "\n".join(out)


def as_written(text: str) -> str:
    """The chapter with every pending suggestion set aside."""
    if "<!-- atlas:" not in text:
        return text
    # Blocks first: a struck space at a paragraph's edge is inside its
    # marker until the inline pass, so a join never eats it.
    out = _hint_re("break", "del").sub("", _join_re("ins").sub("", _empty_re("ins").sub("", text)))
    out = _hint_re("list", "del").sub("", _unwrap_lists(out, "ins"))
    return SUGGESTION_RE.sub(lambda match: match[3] if match[1] == "del" else "", out)


def as_accepted(text: str) -> str:
    """The chapter as it reads with every pending suggestion accepted."""
    if "<!-- atlas:" not in text:
        return text
    out = _hint_re("break", "ins").sub("", _join_re("del").sub("", _empty_re("del").sub("", text)))
    out = _hint_re("list", "ins").sub("", _unwrap_lists(out, "del"))
    return SUGGESTION_RE.sub(lambda match: match[3] if match[1] == "ins" else "", out)


def settled(text: str) -> str:
    """The words nobody is proposing to change: both sides of every
    suggestion left out (block hints are comments the counters drop)."""
    if "<!-- atlas:" not in text:
        return text
    return SUGGESTION_RE.sub("", text)


def suggested(text: str) -> str:
    """The proposed text alone, one passage per insertion."""
    if "<!-- atlas:ins" not in text:
        return ""
    return "\n\n".join(match[3] for match in SUGGESTION_RE.finditer(text) if match[1] == "ins")


def count(text: str) -> int:
    """How many suggestions a chapter holds; an id over two paragraphs is one."""
    if "<!-- atlas:" not in text:
        return 0
    return len(set(_OPEN_RE.findall(text)))
