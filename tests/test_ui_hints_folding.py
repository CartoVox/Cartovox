"""Browser regression: an explanation folds onto the control it explains.

The hint module keeps notes standing for the first few sessions and folds them
behind the control's own tooltip once the app is familiar. Both halves matter,
and both depend on the real markup: a note only folds when it matches
HINT_SELECTOR and the anchor beside it is a control, so a wrapper renamed or a
`<small>` moved out of its parent silently un-folds it. This loads the shipped
index.html rather than a fixture so that stays honest.

The first-run half -- the note standing, still linked by aria-describedby --
is asserted in tests/e2e/test_create_flow.py.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# The module debounces its rescan by 120ms after a mutation.
SETTLE_MS = 350


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.set_default_timeout(5000)
    markup = (ROOT / "web/index.html").read_text()
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', markup, flags=re.S)
    markup = re.sub(r'<link\b[^>]*>', '', markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    # The preference the settings dialog writes, as the page would carry it
    # for someone who has been here before. 'auto' would leave the notes
    # standing and there would be nothing to measure.
    page.evaluate(
        "() => document.documentElement.setAttribute('data-explanations', 'folded')")
    page.add_script_tag(content=(ROOT / "web/ui-hints.js").read_text())
    page.wait_for_function("() => window.AtlasUiHints")
    page.wait_for_timeout(SETTLE_MS)
    yield page
    page.close()


def test_the_search_consequence_becomes_the_buttons_own_tooltip(page):
    """#btn-roll-batch and the `<small>` beside it, from the shipped page."""
    assert "no world is saved" in page.get_attribute("#btn-roll-batch", "data-tip")
    # The sentence stays in the page and stays linked; it is folded, not cut.
    assert page.get_attribute(
        "#btn-roll-batch", "aria-describedby") == "candidate-search-consequence"
    assert "no world is saved" in page.text_content("#candidate-search-consequence")
    assert "hint-collapsed" in page.get_attribute(
        "#candidate-search-consequence", "class")


def test_a_folded_note_keeps_the_tooltip_through_disable_and_enable(page):
    """A control explained by a note is never left stranded by being disabled.

    Its own words are what the tooltip shows throughout. The disabled reason
    reaches aria-description, but not the tooltip: a folded note outranks a
    native title, and interaction-state writes its reason as a title. That
    ranking is long-standing rather than chosen for this case, and it means a
    sighted reader hovering a disabled control of this kind is told what the
    control does rather than why they cannot use it. Recorded here so that
    changing it is a decision rather than an accident.
    """
    page.add_script_tag(content=(ROOT / "web/formatting.js").read_text())
    page.add_script_tag(content=(ROOT / "web/interaction-state.js").read_text())
    page.wait_for_function("() => window.AtlasInteractionState")
    own = page.get_attribute("#btn-roll-batch", "data-tip")

    page.evaluate(
        "() => AtlasInteractionState.setDisabled("
        "document.getElementById('btn-roll-batch'), true, 'Describe a world first.')")
    page.wait_for_timeout(SETTLE_MS)
    assert page.get_attribute("#btn-roll-batch", "data-tip") == own
    assert page.get_attribute(
        "#btn-roll-batch", "aria-description") == "Describe a world first."

    page.evaluate(
        "() => AtlasInteractionState.setDisabled("
        "document.getElementById('btn-roll-batch'), false)")
    page.wait_for_timeout(SETTLE_MS)
    assert page.get_attribute("#btn-roll-batch", "data-tip") == own
    assert page.get_attribute("#btn-roll-batch", "aria-description") is None
