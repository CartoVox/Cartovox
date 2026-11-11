"""Word counting shared by summaries, continuity and the editor status bar.

The rules mirror ``plainText`` in web/prose-analysis.js, which the editor's
status bar and the Insights panel use: layout comments vanish, an embed
counts its caption, a wiki link counts its visible label, and Markdown
syntax (headings, list markers, block quotes, rules) contributes no words.
A chapter must count the same in all three places.

Pending suggestions (suggestions.py) count on neither side: the text struck
for removal is left out, and proposed text is counted apart, as "suggested"
(``suggested_words``), until the author accepts or rejects it.
"""

from __future__ import annotations

import re

from .base import _WORD_RE
from .figures import figure_options
from .suggestions import settled, suggested

_ATLAS_COMMENT_RE = re.compile(r"<!--\s*/?atlas:[^>]*-->")
_EMBED_RE = re.compile(r"!\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]")
_WIKILINK_RE = re.compile(r"\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]")
_MD_LINK_RE = re.compile(r"\[([^\]\n]*)\]\([^)\n]*\)")
_RULE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,}|\*\s\*\s\*)\s*$")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*?)\s*#*\s*$")
_QUOTE_RE = re.compile(r"^\s*>\s?")
_LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_STRONG_RE = re.compile(r"(\*\*|__)(?=\S)([\s\S]*?\S)\1")
_EM_RE = re.compile(r"(\*|_)(?=\S)([^*_\n]*?\S)\1")
_CODE_RE = re.compile(r"`([^`\n]*)`")


def strip_inline_markup(text: str) -> str:
    """Emphasis and code markers carry no words; a drop cap must stay one word."""
    text = _STRONG_RE.sub(r"\2", text)
    text = _EM_RE.sub(r"\2", text)
    return _CODE_RE.sub(r"\1", text)


def _wikilink_label(target: str, alias: str | None) -> str:
    if alias and alias.strip():
        return alias.strip()
    clean = str(target or "").split("#")[0].strip()
    return clean.rsplit("/", 1)[-1]


def plain_text(markdown: str) -> str:
    """The author's words in a chapter, one block per paragraph."""
    text = settled(str(markdown or "").replace("\r\n", "\n").replace("\r", "\n"))
    text = _ATLAS_COMMENT_RE.sub("", text)
    text = _EMBED_RE.sub(lambda m: figure_options(m.group(2) or "")["caption"], text)
    text = _WIKILINK_RE.sub(lambda m: _wikilink_label(m.group(1), m.group(2)), text)
    text = _MD_LINK_RE.sub(r"\1", text)
    blocks = []
    for raw in re.split(r"\n[ \t]*\n+", text):
        cleaned = []
        for line in raw.split("\n"):
            line = line.rstrip()
            if not line.strip() or _RULE_RE.match(line):
                continue
            heading = _HEADING_RE.match(line)
            if heading:
                line = heading.group(1)
            else:
                line = _QUOTE_RE.sub("", line)
                line = _LIST_RE.sub("", line)
            if line.strip():
                cleaned.append(line.strip())
        if cleaned:
            blocks.append(strip_inline_markup(" ".join(cleaned)))
    return "\n\n".join(blocks)


def count_words(text: str) -> int:
    """Unicode word tokens; hyphenated and apostrophe words count once."""
    return len(_WORD_RE.findall(plain_text(text)))


def suggested_words(text: str) -> int:
    """Words in the chapter's pending insertions, counted by the same rules."""
    proposed = suggested(str(text or ""))
    return count_words(proposed) if proposed else 0
