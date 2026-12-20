"""The studios on pages of their own keep Tab inside their native dialogs.

The City builder and the Scene Studio are pages of their own, without the
app's #app root, and did not load modal-focus.js: Tab off a modal dialog's
last control left it for the page behind (the browser's own modal does not
wrap). They load it now, and it manages a page that has only its body.
"""
from __future__ import annotations

from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / 'web'


@pytest.mark.parametrize('page_name', ['city-builder.html', 'scene-studio.html', 'tabletop.html', 'empire-sim.html'])
def test_the_studio_page_loads_the_modal_manager(page_name):
    markup = (WEB / page_name).read_text(encoding='utf-8')
    assert '<script src="modal-focus.js"></script>' in markup


def test_tab_wraps_in_a_native_dialog_on_a_page_without_app(playwright_browser):
    page = playwright_browser.new_page(viewport={'width': 900, 'height': 600})
    try:
        page.set_content('''<!doctype html><html><body>
          <button id="behind">Behind</button>
          <dialog id="only"><p>Keys</p><button id="close">Close</button></dialog>
          <dialog id="two"><button id="first">First</button><button id="last">Last</button></dialog>
        </body></html>''')
        page.add_script_tag(content=(WEB / 'modal-focus.js').read_text(encoding='utf-8'))
        page.evaluate("() => document.getElementById('only').showModal()")
        for _ in range(3):
            page.keyboard.press('Tab')
            assert page.evaluate('() => document.activeElement.id') == 'close'
        page.evaluate("() => { document.getElementById('only').close(); document.getElementById('two').showModal(); }")
        page.locator('#last').focus()
        page.keyboard.press('Tab')
        assert page.evaluate('() => document.activeElement.id') == 'first'
        page.keyboard.press('Shift+Tab')
        assert page.evaluate('() => document.activeElement.id') == 'last'
    finally:
        page.close()
