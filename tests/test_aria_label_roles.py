"""A name needs something to name.

`aria-label` on a plain div, span or p is prohibited (the element has the
generic role, which takes no name): a screen reader drops it, and axe
fails it as aria-prohibited-attr whenever the element is empty, as a list
filled by script is until it is filled. Project review's report coverage
was one; twenty more waited for the day they were empty. Each now says what
it is: a group of controls or readings, or a region of the page.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts.runtime_markup import workspace_markup

ROOT = Path(__file__).resolve().parents[1]
GENERIC = re.compile(r'<(div|span|p)\b([^>]*)>', re.S)
PAGES = sorted(path.name for path in (ROOT / 'web').glob('*.html'))


@pytest.mark.parametrize('page', PAGES)
def test_no_plain_element_in_a_page_carries_a_name_without_a_role(page):
    markup = (workspace_markup(ROOT) if page == 'index.html'
              else (ROOT / 'web' / page).read_text(encoding='utf-8'))
    nameless = []
    for match in GENERIC.finditer(markup):
        attributes = match.group(2)
        if re.search(r'\saria-label(ledby)?=', attributes) and not re.search(r'\srole=', attributes):
            ident = re.search(r'\sid="([^"]+)"', attributes)
            nameless.append(ident.group(1) if ident else attributes.strip()[:80])
    assert nameless == []
