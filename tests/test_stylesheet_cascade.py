"""The shape of the stylesheet stack, which no screenshot can see.

Workspace layout tests hold geometry; these hold the explicit layer contract
and prove that hidden elements survive stronger component and inline styling.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
STYLES = (WEB / "styles.css").read_text(encoding="utf-8")
SURVEY = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
PAGES = sorted(WEB.glob("*.html"))

# Normal rules follow this order; important reset rules run in reverse order.
LAYERS = ("reset", "tokens", "base", "components", "workspaces", "theme", "overrides")


def _without_comments(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _links(page):
    return re.findall(r'<link rel="stylesheet" href="/?([^"]+)"',
                      page.read_text(encoding="utf-8"))


def test_hidden_attribute_and_class_beat_later_layers_and_normal_inline_display(playwright_browser):
    page = playwright_browser.new_page()
    try:
        page.set_content('<main id="app"><div id="hidden-proof" hidden>Hidden</div>'
                         '<div id="class-proof" class="hidden">Hidden by class</div></main>')
        page.add_style_tag(content=STYLES)
        page.add_style_tag(content='''
          @layer overrides { #app #hidden-proof { display: grid !important; } }
          #app #hidden-proof, #app #class-proof { display: flex !important; }
        ''')
        page.evaluate("""() => {
          document.getElementById('hidden-proof').style.display = 'block';
          document.getElementById('class-proof').style.display = 'block';
        }""")
        assert page.locator('#hidden-proof').is_hidden()
        assert page.locator('#class-proof').is_hidden()
        page.locator('#hidden-proof').evaluate('el => el.hidden = false')
        page.locator('#class-proof').evaluate("el => el.classList.remove('hidden')")
        assert page.locator('#hidden-proof').is_visible()
        assert page.locator('#class-proof').is_visible()
    finally:
        page.close()


if __name__ == "__main__":
    unittest.main()
