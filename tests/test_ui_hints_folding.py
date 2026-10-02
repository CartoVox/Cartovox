"""Browser regression: an explanation folds onto the control it explains.

The hint module keeps notes standing for the first few sessions and folds them
behind the control's own tooltip once the app is familiar. Both halves matter,
and both depend on the real markup: a note only folds when it matches
HINT_SELECTOR and the anchor beside it is a control, so a wrapper renamed or a
`<small>` moved out of its parent silently un-folds it. This loads the shipped
index.html rather than a fixture so that stays honest.

The first-run half -- the note standing, still linked by aria-describedby --
is asserted in tests/e2e/test_create_flow.py.

This file also pins what happens when a folded note and a disabled reason want
the same control at the same time: the reason wins until the control returns.
Because that is a question about which tooltip a reader actually sees, the
tests below hover and focus for real and read both tooltips at once. Asserting
attributes alone is what let the two of them share a screen unnoticed.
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


def test_a_note_folds_onto_the_control_it_explains(page):
    """#btn-open-history-editor and the `<p>` inside it, from the shipped page."""
    assert "large editor" in page.get_attribute("#btn-open-history-editor", "data-tip")
    note = "#btn-open-history-editor > p"
    assert "large editor" in page.text_content(note)
    assert "hint-collapsed" in page.get_attribute(note, "class")


def test_a_consequence_stands_even_when_explanations_are_folded(page):
    """Costs, what is saved and what cannot be undone are not explanations a
    reader outgrows. `data-keep-note` keeps them standing under every
    Explanations choice, the explicit Folded included."""
    for note in ("#candidate-search-consequence", "#create-preview-consequence",
                 "#create-generate-consequence", "#trash-policy",
                 "#settings-generation-cost"):
        assert page.get_attribute(note, "data-keep-note") is not None, note
        assert "hint-collapsed" not in (page.get_attribute(note, "class") or ""), note
    assert "nothing is saved" in page.text_content("#candidate-search-consequence")
    assert page.get_attribute("#btn-roll-batch", "data-tip") is None
    assert page.get_attribute(
        "#btn-roll-batch", "aria-describedby") == "candidate-search-consequence"


def wire_disabled_explanations(page):
    """The two modules as index.html loads them, with app.js's startup call.

    Without that call there is no reason tooltip to yield to, and a test can
    conclude the reason never reaches the screen when in fact it does.
    """
    page.add_script_tag(content=(ROOT / "web/formatting.js").read_text())
    page.add_script_tag(content=(ROOT / "web/interaction-state.js").read_text())
    page.wait_for_function("() => window.AtlasInteractionState")
    page.evaluate("() => AtlasInteractionState.setupDisabledExplanations(document)")
    page.wait_for_timeout(SETTLE_MS)


def speaking(page):
    """Which tooltip is on screen, by the classes the two modules own.

    Asserting on rendered visibility would measure the stylesheets, which this
    page deliberately does without.
    """
    return page.evaluate("""() => {
      const hint = document.getElementById('ui-tip');
      const reason = document.getElementById('disabled-action-tooltip');
      return {
        hint: hint && hint.classList.contains('is-visible') ? hint.textContent : null,
        reason: reason && !reason.classList.contains('hidden') ? reason.textContent : null,
      };
    }""")


def hover(page, selector):
    """Settle the scroll before pointing, the way a reader arrives at a control.

    A scroll dismisses the tip that is pending, so hovering something below the
    fold in one motion measures the scroll rather than the hover.
    """
    page.eval_on_selector(selector, "el => el.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(SETTLE_MS)
    page.hover(selector)
    page.wait_for_timeout(SETTLE_MS)
    return speaking(page)


def test_a_disabled_reason_outranks_the_folded_note_until_the_control_returns(page):
    """A blocker is more urgent than a description, and it is temporary.

    While the control cannot be used, the reason speaks and the folded note
    waits; when the control comes back, so do its own words. The note is never
    taken off the control, only kept off the screen, which is what makes the
    second half free.

    This replaces a test that pinned the opposite ranking -- the note winning,
    because interaction-state writes its reason as a native title and a folded
    note outranks one. That ranking was long-standing rather than chosen, and
    it was never only a ranking: both tooltips anchor to the same rectangle, so
    the hint layer's tip (z-index 1000) was drawn over the reason's (z-index
    220) rather than instead of it, covering about two thirds of it including
    all of its text. Yielding is what un-covers it.
    """
    wire_disabled_explanations(page)
    own = page.get_attribute("#btn-open-history-editor", "data-tip")
    assert "large editor" in own

    assert hover(page, "#btn-open-history-editor") == {"hint": own, "reason": None}

    page.mouse.move(0, 0)
    page.evaluate(
        "() => AtlasInteractionState.setDisabled("
        "document.getElementById('btn-open-history-editor'), true, 'Describe a world first.')")
    page.wait_for_timeout(SETTLE_MS)
    assert hover(page, "#btn-open-history-editor") == {
        "hint": None, "reason": "Describe a world first."}
    # Folded, not cut: the note is still the control's own tooltip text, and
    # assistive technology is told the reason as it always was.
    assert page.get_attribute("#btn-open-history-editor", "data-tip") == own
    assert page.get_attribute(
        "#btn-open-history-editor", "aria-description") == "Describe a world first."

    page.mouse.move(0, 0)
    page.evaluate(
        "() => AtlasInteractionState.setDisabled("
        "document.getElementById('btn-open-history-editor'), false)")
    page.wait_for_timeout(SETTLE_MS)
    assert hover(page, "#btn-open-history-editor") == {"hint": own, "reason": None}
    assert page.get_attribute("#btn-open-history-editor", "aria-description") is None


def test_the_handover_happens_under_a_pointer_that_never_moved(page):
    """A control can be blocked while the reader is already resting on it.

    The pointer entered while the control still worked, so no further
    pointerover will fire: whatever is on screen at that moment is what stays
    there. The description has to leave and the reason has to arrive without
    the reader doing anything, or they are left with the wrong answer, or none.
    """
    wire_disabled_explanations(page)
    own = page.get_attribute("#btn-open-history-editor", "data-tip")
    assert hover(page, "#btn-open-history-editor") == {"hint": own, "reason": None}

    page.evaluate(
        "() => AtlasInteractionState.setDisabled("
        "document.getElementById('btn-open-history-editor'), true, 'Describe a world first.')")
    page.wait_for_timeout(SETTLE_MS)
    assert speaking(page) == {"hint": None, "reason": "Describe a world first."}


def test_a_blocked_control_reached_by_keyboard_is_told_why(page):
    """Focus has to answer as hovering does, now that the hint layer stands down.

    A natively disabled control cannot take focus at all, so this is the whole
    of the keyboard case: `#btn-open-current-map` is an anchor the page ships
    already held by aria-disabled, and the reason tooltip used to answer only
    the pointer.
    """
    wire_disabled_explanations(page)
    reason = page.get_attribute("#btn-open-current-map", "data-disabled-reason")
    assert "Open a saved world" in reason

    # Settle the scroll first: a scroll dismisses this tooltip too, so focusing
    # something below the fold in one motion measures the scroll.
    page.eval_on_selector(
        "#btn-open-current-map", "el => el.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(SETTLE_MS)
    page.focus("#btn-open-current-map")
    page.wait_for_timeout(SETTLE_MS)
    assert speaking(page) == {"hint": None, "reason": reason}


def test_a_note_that_is_the_only_caption_in_its_label_folds_once_and_stays(page):
    """`How did you get there? <span class="side-note">optional</span>`.

    The tester report's labels carry their note as the label's only span. The
    fold used to take that span for the label's caption and put the mark
    inside the note itself -- and a note holding a button is content, so the
    next scan unfolded it, the one after folded it again, and "optional"
    flickered at the scan rate for as long as the dialog stood. Once folded,
    nothing in the label may change again, and the mark sits beside the note,
    not in it.
    """
    result = page.evaluate("""() => new Promise(resolve => {
      const label = document.querySelector('label[for="report-steps"]');
      const note = label.querySelector('.side-note');
      let changes = 0;
      const observer = new MutationObserver(records => { changes += records.length; });
      observer.observe(label, {subtree: true, childList: true, attributes: true});
      setTimeout(() => {
        observer.disconnect();
        resolve({
          changes,
          collapsed: note.classList.contains('hint-collapsed'),
          markInsideNote: Boolean(note.querySelector('.hint-mark')),
          markBesideNote: Boolean(label.querySelector(':scope > .hint-mark')),
        });
      }, 700);
    })""")
    assert result == {
        "changes": 0, "collapsed": True,
        "markInsideNote": False, "markBesideNote": True}


def _auto_page(browser, familiar, choice="auto"):
    """The shipped page under the Explanations preference `choice`, with
    `familiar` as the controls this author had used when it loaded -- the
    untried-tools record, in the usage counter's own names."""
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.set_default_timeout(5000)
    markup = (ROOT / "web/index.html").read_text()
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', markup, flags=re.S)
    markup = re.sub(r'<link\b[^>]*>', '', markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    page.evaluate(
        "choice => document.documentElement.setAttribute('data-explanations', choice)",
        choice)
    page.add_script_tag(content=(ROOT / "web/usage.js").read_text())
    page.evaluate(
        "names => { window.AtlasUntriedTools = { familiarNames: () => names }; }",
        familiar)
    page.add_script_tag(content=(ROOT / "web/ui-hints.js").read_text())
    page.wait_for_function("() => window.AtlasUiHints")
    page.wait_for_timeout(SETTLE_MS)
    return page


def _folded(page, selector):
    return "hint-collapsed" in (page.get_attribute(selector, "class") or "")


HISTORY_NOTE = "#btn-open-history-editor > p"


def test_a_newcomer_sees_every_explanation_however_often_the_app_opens(browser):
    """Auto with nothing used: nothing folds. There is no launch count any
    more, so the hundredth launch of an author who never opened Deep Time
    still explains Deep Time."""
    page = _auto_page(browser, [])
    try:
        assert page.evaluate(
            "() => document.querySelectorAll('.hint-collapsed').length") == 0
        assert page.evaluate("() => 'OPEN_SESSIONS' in AtlasUiHints") is False
    finally:
        page.close()


def test_an_explanation_folds_once_its_own_control_has_been_used(browser):
    """The usage counter names the editor button `control:btn-open-history-editor`.
    Once that name is in the record, its note folds onto the button; notes
    about controls never used keep standing."""
    page = _auto_page(browser, ["control:btn-open-history-editor"])
    try:
        assert _folded(page, HISTORY_NOTE)
        assert "large editor" in page.get_attribute(
            "#btn-open-history-editor", "data-tip")
        assert page.evaluate(
            "() => document.querySelectorAll('.hint-collapsed').length") == 1
        standing = page.evaluate("""() => Array.from(
            document.querySelectorAll(AtlasUiHints.HINT_SELECTOR))
            .filter(note => AtlasUiHints.isHintSource(note)).length""")
        assert standing > 100, "the page should carry many other explanations"
    finally:
        page.close()


def test_a_note_in_a_floating_tool_folds_once_the_tool_has_been_opened(browser):
    """A note with no control of its own inside a floating panel belongs to
    the tool: the button that opens the panel (`aria-controls`) is its
    subject -- not the first button in the panel, which is its close. The
    Erosion Lab's note folds once the lab has been used."""
    before = _auto_page(browser, [])
    closed = _auto_page(browser, ["control:btn-close-erosion-lab"])
    after = _auto_page(browser, ["control:btn-erosion-lab"])
    try:
        assert not _folded(before, "#erosion-note")
        assert not _folded(closed, "#erosion-note")
        assert _folded(after, "#erosion-note")
        # Its status line carries live state and is never folded.
        assert not _folded(after, "#erosion-status")
    finally:
        for page in (before, closed, after):
            page.close()


def test_the_explicit_choice_wins_over_familiarity_in_both_directions(browser):
    always = _auto_page(browser, ["control:btn-open-history-editor"], "always")
    folded = _auto_page(browser, [], "folded")
    try:
        assert not _folded(always, HISTORY_NOTE)
        assert _folded(folded, HISTORY_NOTE)
        # And a cost stays standing under Folded as well.
        assert not _folded(folded, "#settings-generation-cost")
    finally:
        always.close()
        folded.close()


def test_asking_a_control_to_explain_itself_is_not_using_it():
    source = (ROOT / "web/untried-tools.js").read_text(encoding="utf-8")
    assert "if (target?.closest?.('.hint-mark')) return;" in source
