"""Shared source-inspection helpers exported by both pytest conftests."""

from __future__ import annotations

import re


def strip_comments(source):
    """JavaScript or CSS with ``/* … */`` and ``// …`` removed."""
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def code_between(source, start, end):
    """The slice from ``start`` up to ``end``, with comments stripped."""
    begin = source.index(start)
    stop = source.index(end, begin + len(start))
    return strip_comments(source[begin:stop])
