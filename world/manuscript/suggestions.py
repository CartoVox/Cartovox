"""Suggestions (tracked changes) saved in a chapter's Markdown.

The editor's Suggest mode (web/manuscript-suggest.js) writes proposed text
as ``<!-- atlas:ins id=… -->…<!-- /atlas:ins -->`` and text proposed for
removal as ``<!-- atlas:del id=… -->…<!-- /atlas:del -->``. Until the author
accepts them they are proposals, so every export reads the chapter as it was
written: insertions left out, deletions kept.
"""
from __future__ import annotations

import re

SUGGESTION_RE = re.compile(
    r"<!-- atlas:(ins|del) id=[A-Za-z0-9_-]{1,40} -->(.*?)<!-- /atlas:\1 -->", re.S)


def as_written(text: str) -> str:
    """The chapter with every pending suggestion set aside."""
    if "<!-- atlas:" not in text:
        return text
    return SUGGESTION_RE.sub(lambda match: match[2] if match[1] == "del" else "", text)


def as_accepted(text: str) -> str:
    """The chapter as it reads with every pending suggestion accepted."""
    if "<!-- atlas:" not in text:
        return text
    return SUGGESTION_RE.sub(lambda match: match[2] if match[1] == "ins" else "", text)
