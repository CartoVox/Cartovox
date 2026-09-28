"""The shape of the stylesheet stack, which no screenshot can see.

The visual baselines prove a refactor left the screens alone; these hold the
decisions that let it: one chrome sheet instead of two, one rule for the
hidden attribute instead of a patch per component, and cascade layers only
where a layer is known not to reorder anything.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
STYLES = (WEB / "styles.css").read_text(encoding="utf-8")
SURVEY = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
PAGES = sorted(WEB.glob("*.html"))

#: Every cascade layer in the stack. An unlayered rule outranks every layer,
#: so moving a sheet into one reorders it against every sheet still outside:
#: rules it used to beat on specificity start losing. A new name here is a
#: decision that needs its own pixel proof, not a tidy-up.
LAYERS = ("reset",)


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
        self.assertGreaterEqual(
            body.count(":where(:root):not(:has(> .scene-page)) {"), 6)
        self.assertIn(":where(body:not(.scene-page)) :is(h1, h2, h3, h4)", body)
        self.assertIn(":where(body:not(.scene-page)) .icon", body)

    def test_only_known_layers_exist(self):
        found = set()
        for sheet in sorted(WEB.glob("*.css")):
            text = _without_comments(sheet.read_text(encoding="utf-8"))
            found |= set(re.findall(r"@layer\s+([\w.-]+)", text))
        self.assertEqual(found, set(LAYERS))


class HiddenAttributeTests(unittest.TestCase):
    def test_one_rule_hides_every_hidden_element(self):
        """A component's own `display` used to beat the browser's [hidden]
        rule, so each one needed a patch and any that lacked one showed a
        control its script had hidden. The reset layer's !important outranks
        every unlayered declaration, normal or !important."""
        block = STYLES[STYLES.index("@layer reset {"):]
        block = block[:block.index("\n}") + 2]
        self.assertIn("[hidden] { display: none !important; }", block)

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


if __name__ == "__main__":
    unittest.main()
