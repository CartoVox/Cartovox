"""Shared helpers for tests that assert on JavaScript and CSS source.

Several suites here check that a file does *not* contain something — no
`innerHTML`, no literal fallback inside `var()`, no storage key outside its
owner. Those assertions kept failing against the comment that explained the
very rule being asserted, four separate times across the App settings work.

`strip_comments` is the fix, and it lives here so the next suite that needs it
finds it instead of rediscovering the problem.
"""

import re


def strip_comments(source):
    """JavaScript or CSS with `/* … */` and `// …` removed.

    Prose describing a pattern is not an instance of it. Assertions about
    absence should run against code.
    """
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def code_between(source, start, end):
    """The slice from `start` up to `end`, with comments stripped."""
    begin = source.index(start)
    stop = source.index(end, begin + len(start))
    return strip_comments(source[begin:stop])
