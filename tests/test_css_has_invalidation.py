"""No stylesheet rule may make every `:has()` on the page restyle its subtree.

Chromium keeps one invalidation set for the `:has()` pseudo-class. A rule
with `:has()` before a combinator and a subject that names nothing --
`X:has(...) > :not(.y)` or `X:has(...) > *` -- turns that set into "every
descendant", so any change of text or class under any `:has()` anchor
(<body>, the World tab, the studio layout) restyles the whole visible page.
One such rule in campaign.css made each coordinate readout update during a
map drag a 20-40 ms style recalculation, and the drag ran at 7-12 frames a
second (docs/scientific-evidence/map-pan-zoom-2026-10-18). A rule in an
inactive media query costs nothing until the window matches it, then the
same.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _without_comments(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _preludes(text):
    """Every style rule's selector text, including rules nested in at-rules."""
    body = _without_comments(text)
    start = 0
    for index, char in enumerate(body):
        if char in "{};":
            if char == "{":
                prelude = body[start:index].strip()
                if prelude and not prelude.startswith("@"):
                    yield prelude
            start = index + 1


def _split_top(text, separators):
    parts, depth, current = [], 0, ""
    for char in text:
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        if depth == 0 and char in separators:
            parts.append(current)
            current = ""
            continue
        current += char
    parts.append(current)
    return parts


def _compounds(selector):
    spaced = re.sub(r"\s*([>+~])\s*", r" \1 ", selector.strip())
    return [part for part in _split_top(spaced, " ") if part and part not in ">+~"]


def _strip_functional(compound, name):
    out, index = "", 0
    while True:
        found = compound.find(f":{name}(", index)
        if found < 0:
            return out + compound[index:]
        out += compound[index:found]
        depth, cursor = 0, found + len(name) + 1
        while cursor < len(compound):
            if compound[cursor] == "(":
                depth += 1
            elif compound[cursor] == ")":
                depth -= 1
                if depth == 0:
                    break
            cursor += 1
        index = cursor + 1


def _subject_names_nothing(compound):
    """True when the subject has no id, class, attribute or element name of
    its own (what is inside :not() does not narrow which elements change)."""
    bare = re.sub(r"::[\w-]+(\([^)]*\))?", "", compound)
    bare = _strip_functional(bare, "not")
    bare = _strip_functional(bare, "has")
    return not re.search(r"[#.\[]|^[a-zA-Z]|:(is|where)\(", bare)


def broad_has_rules(text):
    found = []
    for prelude in _preludes(text):
        for selector in _split_top(prelude, ","):
            compounds = _compounds(selector)
            if len(compounds) < 2:
                continue
            if any(":has(" in compound for compound in compounds[:-1]) \
                    and _subject_names_nothing(compounds[-1]):
                found.append(" ".join(selector.split()))
    return found


class HasInvalidationTests(unittest.TestCase):
    def test_the_scanner_finds_the_shapes_that_cost_a_page_restyle(self):
        sample = """
        .a:has(> .b:not(.hidden)) > :not(.b) { flex-shrink: 0; }
        @media (max-width: 899px) { #v:has(.c) > * { display: none; } }
        .a:has(.b) > .c { color: red; }
        .a:has(.b) > :where(.c, .d) { color: red; }
        .a > :not(.b):has(~ .c) { color: red; }
        .a:not(:has(> :not([hidden]))) { display: none; }
        summary:has(> .ledge)::before { content: ''; }
        """
        self.assertEqual(broad_has_rules(sample), [
            ".a:has(> .b:not(.hidden)) > :not(.b)",
            "#v:has(.c) > *",
        ])

    def test_no_stylesheet_has_a_rule_that_restyles_every_has_subtree(self):
        offenders = {
            sheet.name: broad_has_rules(sheet.read_text(encoding="utf-8"))
            for sheet in sorted(WEB.glob("*.css"))
        }
        self.assertEqual({name: rules for name, rules in offenders.items() if rules}, {})


if __name__ == "__main__":
    unittest.main()
