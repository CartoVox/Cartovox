"""Shared helpers for tests that assert on JavaScript and CSS source.

Several suites here check that a file does *not* contain something — no
`innerHTML`, no literal fallback inside `var()`, no storage key outside its
owner. Those assertions kept failing against the comment that explained the
very rule being asserted, four separate times across the App settings work.

`strip_comments` is the fix, and it lives here so the next suite that needs it
finds it instead of rediscovering the problem.
"""

from source_helpers import code_between, strip_comments


__all__ = ("code_between", "strip_comments")
