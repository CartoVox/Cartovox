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


class StylesheetStackTests(unittest.TestCase):
    def test_redesign_css_is_folded_into_the_survey_sheet(self):
        self.assertFalse((WEB / "redesign.css").exists())
        for page in PAGES:
            self.assertNotIn("redesign.css", _links(page), page.name)
        # The desk comes first in the one sheet, so it still loses ties to
        # the Survey Sheet exactly as it did from the file before it.
        self.assertLess(SURVEY.index("Part one: the cartographer's desk"),
                        SURVEY.index("Part two: the Survey Sheet"))

    def test_the_desk_stays_off_scene_studio(self):
        """Scene Studio loads survey-sheet.css but never loaded the desk.

        Its tokens (a different --display face among them) and its two bare
        element rules would restyle the scene page, so they are guarded, and
        the guard adds no specificity. A bare `:root {` block would also be
        read as this sheet's token block by test_theme_tokens.
        """
        self.assertIn("survey-sheet.css", _links(WEB / "scene-studio.html"))
        self.assertIn('<body class="scene-page">',
                      (WEB / "scene-studio.html").read_text(encoding="utf-8"))
        body = _without_comments(SURVEY)
        self.assertNotIn(":root {", body)
        # The desk's remaining token blocks stay here, guarded.
        self.assertGreaterEqual(
            body.count(":where(:root):not(:has(> .scene-page)) {"), 2)
        # The icon masks (web/icons.css, tools/build_icons.py) are only
        # --icn-* pictures, which restyle nothing by themselves, so since
        # 2026-11-26 they reach Scene Studio too (its rail wears them). They
        # still add no specificity and are not a bare token block.
        icons = _without_comments((WEB / "icons.css").read_text(encoding="utf-8"))
        self.assertIn(":where(:root) {", icons)
        self.assertNotIn(":root {", icons)
        self.assertNotRegex(icons, r"--(?!icn-)[\w-]+\s*:")
        # The desk's own tokens moved to the design system with the guard.
        design = _without_comments((WEB / "design-system.css").read_text(encoding="utf-8"))
        self.assertIn(":where(:root):not(:has(> .scene-page)) {", design)
        self.assertIn('--display: var(--sans);', design)
        self.assertIn(":where(body:not(.scene-page)) :is(h1, h2, h3, h4)", body)
        # The desk's bare .icon stroke rule is gone: one line weight for every
        # icon comes from --icon-line (web/icons.css, tools/build_icons.py).
        self.assertNotIn("\n.icon {", body)

    def test_only_known_layers_exist(self):
        found = set()
        for sheet in sorted(WEB.glob("*.css")):
            text = _without_comments(sheet.read_text(encoding="utf-8"))
            found |= set(re.findall(r"@layer\s+([\w.-]+)", text))
        self.assertEqual(found, set(LAYERS))


class HiddenAttributeTests(unittest.TestCase):
    def test_every_page_that_relies_on_it_loads_it(self):
        for page in PAGES:
            links = _links(page)
            if not links:
                continue
            if "styles.css" in links:
                self.assertEqual(links[0], "styles.css", page.name)
                continue
            # A page without styles.css keeps its own patches.
            for name in links:
                sheet = _without_comments((WEB / name).read_text(encoding="utf-8"))
                self.assertRegex(sheet, r"\[hidden\]\s*\{\s*display:\s*none",
                                 f"{page.name} loads {name} without styles.css")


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
