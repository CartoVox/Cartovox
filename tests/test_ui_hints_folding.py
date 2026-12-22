"""Browser regression: an explanation folds onto the control it explains.

The hint module keeps notes standing for the first few sessions and folds them
behind the control's own tooltip once the app is familiar. Both halves matter,
and both depend on the real markup: a note only folds when it matches
HINT_SELECTOR and the anchor beside it is a control, so a wrapper renamed or a
`<small>` moved out of its parent silently un-folds it. This loads the shipped
index.html, with the App settings markup it mounts on first open, rather than
a fixture so that stays honest.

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

from scripts.runtime_markup import workspace_markup

ROOT = Path(__file__).resolve().parents[1]

# How long a tip waits under the pointer before it shows.
TIP_DELAY_MS = int(re.search(
    r"TIP_DELAY_MS = (\d+)", (ROOT / "web/ui-hints.js").read_text()).group(1))


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.set_default_timeout(5000)
    markup = workspace_markup(ROOT)
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', markup, flags=re.S)
    markup = re.sub(r'<link\b[^>]*>', '', markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    # Time runs as usual, but tip_delay_passed can move it on at once.
    page.clock.install()
    # The default preference since Delta V5: explanations on hover.
    page.evaluate(
        "() => document.documentElement.setAttribute('data-explanations', 'folded')")
    page.add_script_tag(content=(ROOT / "web/ui-hints.js").read_text())
    # The module's first scan runs as it loads, before it starts watching, so
    # the page is folded and nothing is pending once the module is there.
    page.wait_for_function("() => window.AtlasUiHints")
    yield page
    page.close()


def test_a_note_folds_onto_the_control_it_explains(page):
    """#btn-open-history-editor and the `<p>` inside it, from the shipped page."""
    assert "own land share" in page.get_attribute("#btn-open-history-editor", "data-tip")
    note = "#btn-open-history-editor > p"
    assert "own land share" in page.text_content(note)
    assert "hint-collapsed" in page.get_attribute(note, "class")


def test_a_consequence_stands_even_when_explanations_are_folded(page):
    """Costs, what is saved and what cannot be undone are not explanations a
    reader outgrows. `data-keep-note` keeps them standing under every
    Explanations choice, the explicit Folded included."""
    for note in ("#create-preview-consequence",
                 "#trash-policy", "#settings-generation-cost"):
        assert page.get_attribute(note, "data-keep-note") is not None, note
        assert "hint-collapsed" not in (page.get_attribute(note, "class") or ""), note
    # Generate is described by the Build sheet's own facts -- what it makes
    # and the room it takes -- which are readouts, never folded notes.
    for fact in ("#create-build-output", "#create-build-cost"):
        assert "hint-collapsed" not in (page.get_attribute(fact, "class") or ""), fact
    assert page.locator('#candidate-search-consequence').count() == 0
    # Every search depth is said as a time (c2d053d7).
    options = page.locator('#brief-budget option')
    assert options.count() == page.locator('#brief-budget option[data-time]').count() == 6
    assert page.get_attribute("#btn-roll-batch", "data-tip") == "Score seeds against the brief"
    assert page.get_attribute("#btn-roll-batch", "aria-describedby") is None


def rescanned(page):
    """Wait for the hint layer to scan everything changed before this call.

    The module rescans 120ms after a change and takes every native title it
    finds, so a title written on a hidden probe is gone once a scan has run
    over everything that changed before it. The check that the tip on screen
    still belongs there runs straight after each such scan, so it has run too.
    """
    page.evaluate("""() => {
      let probe = document.getElementById('hint-scan-probe');
      if (!probe) {
        probe = document.createElement('span');
        probe.id = 'hint-scan-probe';
        probe.hidden = true;
        probe.textContent = 'scan probe';
        document.body.appendChild(probe);
      }
      probe.title = 'scanned';
    }""")
    page.wait_for_function(
        "() => !document.getElementById('hint-scan-probe').hasAttribute('title')")


def tip_delay_passed(page):
    """Let a tip that is coming arrive.

    A tip shows TIP_DELAY_MS after the pointer reaches its control, so which
    tooltip is on screen, and whether one is staying off it, is only settled
    once that much time has passed. The page runs on Playwright's clock, so
    that time passes at once.
    """
    page.clock.run_for(TIP_DELAY_MS)


def scroll_into_view(page, selector):
    """Centre a control and wait for the page to report the scroll.

    Both tooltips close on a scroll event, which arrives a frame after the
    scroll itself, so pointing or focusing before it lands has it dismiss what
    the reader was just shown. No scroll, no event: nothing to wait for.
    """
    page.eval_on_selector(selector, """el => new Promise(done => {
      const offsets = () => {
        const out = [scrollX, scrollY];
        for (let node = el.parentElement; node; node = node.parentElement) {
          out.push(node.scrollLeft, node.scrollTop);
        }
        return out.join();
      };
      const before = offsets();
      el.scrollIntoView({block: 'center'});
      if (offsets() === before) done();
      else addEventListener('scroll', () => done(), {capture: true, once: true});
    })""")


def wire_disabled_explanations(page):
    """The two modules as index.html loads them, with app.js's startup call.

    Without that call there is no reason tooltip to yield to, and a test can
    conclude the reason never reaches the screen when in fact it does.
    """
    page.add_script_tag(content=(ROOT / "web/formatting.js").read_text())
    page.add_script_tag(content=(ROOT / "web/interaction-state.js").read_text())
    page.wait_for_function("() => window.AtlasInteractionState")
    page.evaluate("() => AtlasInteractionState.setupDisabledExplanations(document)")
    rescanned(page)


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
    scroll_into_view(page, selector)
    page.hover(selector)
    tip_delay_passed(page)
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
    assert "own land share" in own

    assert hover(page, "#btn-open-history-editor") == {"hint": own, "reason": None}

    page.mouse.move(0, 0)
    page.evaluate(
        "() => AtlasInteractionState.setDisabled("
        "document.getElementById('btn-open-history-editor'), true, 'Describe a world first.')")
    rescanned(page)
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
    rescanned(page)
    assert hover(page, "#btn-open-history-editor") == {"hint": own, "reason": None}
    assert page.get_attribute("#btn-open-history-editor", "aria-description") is None


def test_a_reason_leaves_with_a_page_that_is_put_away(page):
    """Pressing "Open the city builder" in Make blocks the button while the
    studio opens, and the studio's frame then takes its page's place. The
    pointer never left the button, so its reason stayed over the studio."""
    wire_disabled_explanations(page)
    for leaves in ("el.style.display = 'none'", "el.remove()"):
        page.evaluate("""() => {
          const button = document.createElement('button');
          button.id = 'opens-a-studio';
          button.textContent = 'Open';
          document.body.prepend(button);
          AtlasInteractionState.setDisabled(button, true, 'Opening the studio.');
        }""")
        rescanned(page)
        assert hover(page, "#opens-a-studio")["reason"] == "Opening the studio."
        page.evaluate("() => { const el = document.getElementById('opens-a-studio'); %s; }" % leaves)
        page.wait_for_function(
            "() => document.getElementById('disabled-action-tooltip').classList.contains('hidden')",
            timeout=3000)
        page.evaluate("() => document.getElementById('opens-a-studio')?.remove()")
        page.mouse.move(0, 0)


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
    rescanned(page)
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
    scroll_into_view(page, "#btn-open-current-map")
    page.focus("#btn-open-current-map")
    tip_delay_passed(page)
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
    page.evaluate("""() => {
      const label = document.querySelector('label[for="report-steps"]');
      window.labelChanges = 0;
      window.labelObserver = new MutationObserver(records => {
        window.labelChanges += records.length;
      });
      window.labelObserver.observe(
        label, {subtree: true, childList: true, attributes: true});
    }""")
    # A flicker is each scan undoing the last, so let several run over it.
    for _ in range(3):
        rescanned(page)
    result = page.evaluate("""() => {
      window.labelObserver.disconnect();
      const label = document.querySelector('label[for="report-steps"]');
      const note = label.querySelector('.side-note');
      return {
        changes: window.labelChanges,
        collapsed: note.classList.contains('hint-collapsed'),
        markInsideNote: Boolean(note.querySelector('.hint-mark')),
        markBesideNote: Boolean(label.querySelector(':scope > .hint-mark')),
      };
    }""")
    assert result == {
        "changes": 0, "collapsed": True,
        "markInsideNote": False, "markBesideNote": True}


def test_fold_header_explains_itself_without_nested_controls(page):
    # The fixture loads every shipped fold; move this one out of closed
    # ancestor disclosures so pointer and keyboard activation are possible.
    page.locator('details.render-art-library').evaluate('el=>document.body.prepend(el)')
    summary = page.locator('details.render-art-library > summary')
    assert summary.get_attribute('data-tip')
    assert summary.locator('button, a, input').count() == 0
    fold = page.locator('details.render-art-library')
    assert not fold.evaluate('el => el.open')
    summary.click()
    assert fold.evaluate('el => el.open')
    summary.focus()
    summary.press('Enter')
    assert not fold.evaluate('el => el.open')
    page.keyboard.press('Tab')
    page.keyboard.press('Shift+Tab')
    tip_delay_passed(page)
    assert speaking(page)['hint'] == summary.get_attribute('data-tip')


def _page_with(browser, choice=None):
    """The shipped page under the Explanations preference `choice` (None:
    the attribute unset, as before the preference loads)."""
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.set_default_timeout(5000)
    markup = workspace_markup(ROOT)
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', markup, flags=re.S)
    markup = re.sub(r'<link\b[^>]*>', '', markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    if choice:
        page.evaluate(
            "choice => document.documentElement.setAttribute('data-explanations', choice)",
            choice)
    page.add_script_tag(content=(ROOT / "web/ui-hints.js").read_text())
    # Folded as it loads: see the page fixture.
    page.wait_for_function("() => window.AtlasUiHints")
    return page


def _folded(page, selector):
    return "hint-collapsed" in (page.get_attribute(selector, "class") or "")


HISTORY_NOTE = "#btn-open-history-editor > p"


def test_explanations_live_on_hover_unless_the_author_asks_to_see_them(browser):
    """Delta V5: notes fold behind their mark from the first visit ("explain
    them on hover, not blasting text at their faces"). Always show is the
    one way back; a cost stands either way."""
    folded = _page_with(browser, "folded")
    always = _page_with(browser, "always")
    try:
        assert _folded(folded, HISTORY_NOTE)
        assert folded.get_attribute("#btn-open-history-editor", "data-tip")
        assert not _folded(always, HISTORY_NOTE)
        assert always.evaluate(
            "() => document.querySelectorAll('.hint-collapsed').length") == 0
        assert not _folded(folded, "#settings-generation-cost")
        assert not _folded(always, "#settings-generation-cost")
    finally:
        folded.close()
        always.close()


def test_switching_to_visible_notes_preserves_the_buttons_hover_help(page):
    words = page.evaluate("""() => {
      const button = document.createElement('button');
      button.dataset.tip = 'Open the saved document.';
      button.innerHTML = 'Reopen <small class="field-help">The saved version will open.</small>';
      document.body.appendChild(button);
      const hints = window.AtlasUiHints.instance;
      hints.refresh();
      const folded = hints.explanationFor(button);
      document.documentElement.setAttribute('data-explanations', 'always');
      hints.refresh();
      return [folded, hints.explanationFor(button),
              hints.explanationFor(document.getElementById('btn-open-history-editor'))];
    }""")
    assert words[:2] == ["The saved version will open.", "Open the saved document."]
    assert "own land share" in words[2]


def test_asking_a_control_to_explain_itself_is_not_using_it():
    source = (ROOT / "web/untried-tools.js").read_text(encoding="utf-8")
    assert "if (target?.closest?.('.hint-mark')) return;" in source


def test_a_note_that_is_its_containers_only_content_is_a_state_and_stands(page):
    """"No sessions yet.", "Reading the tongues…": a list's only line is what
    the list says, not an explanation of a control beside it. Folded behind
    a mark, the list said nothing (the gate caught Narrative impact)."""
    result = page.evaluate("""() => {
      const host = document.createElement('div');
      host.innerHTML = '<div id="sole-list"><p class="side-note">No sessions yet.</p></div>'
        + '<label id="with-words">How did you get there? <span class="side-note">optional</span></label>'
        + '<div id="beside"><strong>Seed</strong><p class="side-note">Any whole number.</p></div>';
      document.body.appendChild(host);
      const read = sel => AtlasUiHints.isHintSource(document.querySelector(sel));
      const out = {sole: read('#sole-list > .side-note'),
                   words: read('#with-words > .side-note'),
                   beside: read('#beside > .side-note')};
      host.remove();
      return out;
    }""")
    assert result == {"sole": False, "words": True, "beside": True}


def test_pending_realms_rebuild_cost_never_folds(page):
    page.add_script_tag(content=(ROOT / "web/realms-control.js").read_text())
    page.evaluate("""() => {
      const host=document.createElement('div');
      host.id='test-realms-host';host.dataset.realmsHost='row';
      document.body.appendChild(host);
      const controller=AtlasRealmsControl.create({document,
        worldId:()=> 'world-cost',
        worldSetting:()=>({available:true,civilisation:'full',realm_source:'generated',
          build_realms:true,build_roads:true,build_sea_lanes:false,counts:{realms:2}}),
        fetch:async()=>({ok:true,json:async()=>({price:{starts_at:'peoples',seconds:12}})})});
      controller.init();controller.render();
      host.querySelector('[data-realms-action="change"]').click();
    }""")
    note = '#test-realms-host [data-realms-cost]'
    page.wait_for_function("""() => document.querySelector(
      '#test-realms-host [data-realms-cost]')?.textContent.includes('about 12 s')""")
    rescanned(page)
    assert "hint-collapsed" not in (page.get_attribute(note, "class") or "")
    assert page.evaluate("""() => !AtlasUiHints.isHintSource(
      document.querySelector('#test-realms-host [data-realms-cost]'))""")


def test_a_summary_holding_several_notes_reads_them_all_and_never_flips(page):
    """Several notes folded on to one control (a fold's summary): its tip
    reads them in order, written once. Each note wrote its own words
    before, so the tip flipped between them on every scan, an attribute
    write each time: sixteen a second on the World map at rest."""
    summaries = page.evaluate("""() => {
      const held = [...document.querySelectorAll('summary')]
        .filter(summary => [...document.querySelectorAll('.hint-collapsed')]
          .filter(note => note.hintControl === summary).length > 1);
      window.tipWrites = 0;
      window.tipObserver = new MutationObserver(records => {
        window.tipWrites += records.filter(r => r.attributeName === 'data-tip').length;
      });
      for (const summary of held) window.tipObserver.observe(summary, {attributes: true});
      return held.map(summary => ({
        tip: summary.getAttribute('data-tip') || '',
        notes: summary.hintNotes.map(note => note.textContent.replace(/\\s+/g, ' ').trim()),
      }));
    }""")
    assert summaries, "the shipped page has a fold whose summary holds several notes"
    for summary in summaries:
        assert summary["tip"] == " ".join(note for note in summary["notes"] if note)
    for _ in range(3):
        page.evaluate("() => document.body.appendChild(document.createElement('i'))")
        rescanned(page)
    assert page.evaluate("() => { window.tipObserver.disconnect(); return window.tipWrites; }") == 0


def test_changed_readouts_do_not_rescan_the_document(page):
    page.evaluate("""() => {
      const readout = document.createElement('div');
      document.body.append(readout);
      const original = Element.prototype.querySelectorAll;
      window.scans = 0;
      Element.prototype.querySelectorAll = function (...args) {
        if (this === document.body) window.scans++;
        return original.apply(this, args);
      };
      readout.textContent = '11° N';
      const tool = document.createElement('button');
      tool.id = 'added-tool';
      tool.title = 'Open the map';
      readout.append(tool);
    }""")
    page.clock.run_for(250)
    assert page.get_attribute('#added-tool', 'data-tip') == 'Open the map'
    assert page.evaluate('window.scans') == 0


def test_removed_and_rewritten_notes_update_their_own_control(page):
    page.evaluate("""() => {
      const button = document.createElement('button');
      button.id = 'test-folded-control';
      button.innerHTML = 'Edit <small class="side-note">First note</small>';
      document.body.append(button);
    }""")
    selector = '#test-folded-control'
    page.wait_for_function("document.querySelector('#test-folded-control').dataset.tip === 'First note'")
    page.eval_on_selector(selector + ' small', "note => note.textContent = 'Second note'")
    assert page.get_attribute(selector, 'data-tip') == 'Second note'
    page.eval_on_selector(selector + ' small', 'note => note.remove()')
    assert not page.get_attribute(selector, 'data-tip')
