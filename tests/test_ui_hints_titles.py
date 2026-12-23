"""Browser regression: a tooltip follows the title it was made from.

Controls rewrite their own `title` while the user works -- a word count that
climbs, an undo label, a toggle that flips between Show and Hide. The hint
module moves every native title into `data-tip`, so a tip that only ever read
the first title would freeze there while the control kept changing.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

MARKUP = """
<main>
  <button id="counter" type="button">1,000 words</button>
  <button id="authored" type="button" data-tip="Authored tip">Authored</button>
  <button id="noted" type="button">Save
    <small class="field-help">Saves the chapter</small>
  </button>
  <button id="named" type="button"></button>
  <button id="untried" type="button" aria-expanded="false" aria-controls="more"
    aria-label="You have not tried 11 of 11 tools. Show them.">11</button>
  <button id="options" type="button" aria-expanded="false" aria-controls="more">Compare</button>
  <div id="more"></div>
  <button id="aid" type="button" aria-label="Rivers" data-tip-name="Rivers" title="Show or hide the rivers"></button>
  <button id="export" type="button" title="Export the finished map">Export</button>
  <button id="solve" type="button">Calculate</button>
  <label for="look">Map look</label><select id="look"></select>
  <label>Amount<input id="amount" type="range"></label>
</main>
"""

@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 900, "height": 700})
    page.set_default_timeout(5000)
    page.route("**/*", lambda route: route.abort())
    page.set_content(MARKUP)
    # Explanations only fold themselves away once the app is familiar, which
    # is a count this page has no history for. Ask for folded notes outright
    # so the ranking between a note and a title is what is under test.
    page.evaluate(
        "() => document.documentElement.setAttribute('data-explanations', 'folded')")
    page.add_style_tag(content=(ROOT / "web/survey-sheet.css").read_text())
    for name in ("formatting.js", "interaction-state.js", "ui-hints.js"):
        page.add_script_tag(content=(ROOT / "web" / name).read_text())
    page.wait_for_function("() => window.AtlasUiHints && window.AtlasInteractionState")
    yield page
    page.close()


def title_taken(page, selector):
    """Wait for the hint layer to take the title the control was just given.

    The module rescans 120ms after a change and removes every title it
    converts, emptied ones included, so the attribute being gone is the sign
    that its scan has run over this control.
    """
    page.wait_for_function(
        "selector => !document.querySelector(selector).hasAttribute('title')",
        arg=selector)


def set_title(page, selector, value):
    page.evaluate(
        "([selector, value]) => document.querySelector(selector).title = value",
        [selector, value],
    )
    title_taken(page, selector)


def set_disabled(page, selector, disabled, reason=""):
    # interaction-state writes the reason, or the control's own words when it
    # returns, as a native title for the hint layer to take.
    page.evaluate(
        "([selector, disabled, reason]) => AtlasInteractionState.setDisabled("
        "document.querySelector(selector), disabled, reason)",
        [selector, disabled, reason],
    )
    title_taken(page, selector)


def tip_of(page, selector):
    return page.eval_on_selector(selector, "node => node.getAttribute('data-tip')")


def label_of(page, selector):
    return page.eval_on_selector(selector, "node => node.getAttribute('aria-label')")


def test_update_notes_are_a_dialog_description_only_and_controls_keep_their_help(page):
    assert page.evaluate("""() => {
      const panel = document.createElement('div');
      panel.setAttribute('role', 'dialog');
      panel.setAttribute('aria-describedby', 'notes');
      panel.innerHTML = '<p id="notes">Changes in this version</p><button data-tip="Keep reading">More</button>';
      document.body.appendChild(panel);
      return [...panel.children].map(node => AtlasUiHints.instance.explanationFor(node));
    }""") == ['', 'Keep reading']


def test_new_candidate_explains_itself_before_the_mutation_observer_runs(page):
    # Insert and read in one browser task, as soon as a workshop renders its cards.
    readings = page.evaluate("""() => {
      const preview = document.createElement('button');
      preview.title = 'Open the map to inspect its terrain at a larger scale.';
      preview.setAttribute('aria-label', 'Enlarge candidate map for seed 123');
      const image = preview.appendChild(document.createElement('img'));
      image.title = 'Candidate relief';
      document.querySelector('main').append(preview);
      const hints = AtlasUiHints.instance;
      const first = hints.explanationFor(image);
      preview.title = 'Inspect the new candidate.';
      return [first, hints.explanationFor(preview), image.title, preview.getAttribute('aria-label')];
    }""")
    assert readings == ['Open the map to inspect its terrain at a larger scale.',
                        'Inspect the new candidate.', 'Candidate relief', 'Enlarge candidate map for seed 123']


def test_a_rewritten_title_replaces_the_tip_it_wrote(page):
    set_title(page, "#counter", "1,000 words · 12 paragraphs")
    assert tip_of(page, "#counter") == "1,000 words · 12 paragraphs"
    # The native title is spent: the styled tip is the only one left.
    assert page.eval_on_selector("#counter", "node => node.hasAttribute('title')") is False

    set_title(page, "#counter", "2,400 words · 31 paragraphs")
    assert tip_of(page, "#counter") == "2,400 words · 31 paragraphs"


def test_a_title_never_overwrites_a_tip_authored_in_the_markup(page):
    set_title(page, "#authored", "Native title")
    assert tip_of(page, "#authored") == "Authored tip"

    # ...and clearing that title leaves the authored tip standing.
    set_title(page, "#authored", "")
    assert tip_of(page, "#authored") == "Authored tip"


def test_a_folded_notes_tip_outranks_a_changing_title(page):
    assert tip_of(page, "#noted") == "Saves the chapter"

    set_title(page, "#noted", "Keyboard shortcut: Ctrl+S")
    assert tip_of(page, "#noted") == "Saves the chapter"


def test_clearing_a_title_clears_the_tip_it_stood_for(page):
    set_title(page, "#counter", "Chapter is open")
    assert tip_of(page, "#counter") == "Chapter is open"

    set_title(page, "#counter", "")
    assert tip_of(page, "#counter") is None


def test_an_icon_only_control_takes_its_name_from_its_title(page):
    # Only the first segment becomes the name; the rest stays tooltip copy.
    # Whether a later title may rewrite that name is a separate question this
    # test deliberately does not settle.
    set_title(page, "#named", "Fullscreen: show this map alone")
    assert page.eval_on_selector("#named", "node => node.getAttribute('aria-label')") == "Fullscreen"
    assert tip_of(page, "#named") == "Fullscreen: show this map alone"


def test_a_renamed_icon_follows_its_title_unless_the_markup_named_it(page):
    """The question the test above leaves open.

    An icon that flips meaning -- Play becoming Pause -- has to rename itself
    or anyone reading the page aloud is told the wrong thing. A name the
    markup chose is nobody else's to overwrite.
    """
    set_title(page, "#named", "Play: start the run")
    assert label_of(page, "#named") == "Play"

    set_title(page, "#named", "Pause: stop the run")
    assert label_of(page, "#named") == "Pause"

    page.evaluate(
        "() => document.querySelector('#named').setAttribute('aria-label', 'Chosen name')")
    set_title(page, "#named", "Play: start the run")
    assert label_of(page, "#named") == "Chosen name"
    # The tooltip still follows the title; only the name is spoken for.
    assert tip_of(page, "#named") == "Play: start the run"


def test_a_tip_on_screen_follows_the_title_under_the_pointer(page):
    set_title(page, "#counter", "1,000 words · 12 paragraphs")
    page.hover("#counter")
    page.wait_for_selector("#ui-tip.is-visible")
    assert page.text_content("#ui-tip") == "1,000 words · 12 paragraphs"

    # No second hover: the pointer has not moved, the control counted up.
    set_title(page, "#counter", "2,400 words · 31 paragraphs")
    assert page.text_content("#ui-tip") == "2,400 words · 31 paragraphs"
    assert "is-visible" in page.get_attribute("#ui-tip", "class")


def test_a_control_takes_its_own_tip_back_when_it_is_enabled_again(page):
    """interaction-state reads the title back, which the conversion removed.

    Without the data-tip fallback the original is never captured and the
    reason is never withdrawn, so an available action goes on explaining why
    it is not.
    """
    assert tip_of(page, "#export") == "Export the finished map"

    set_disabled(page, "#export", True, "Generate a world first")
    assert tip_of(page, "#export") == "Generate a world first"

    set_disabled(page, "#export", False)
    assert tip_of(page, "#export") == "Export the finished map"


def test_a_control_with_no_tip_of_its_own_is_left_with_none(page):
    set_disabled(page, "#solve", True, "Choose two places first.")
    assert tip_of(page, "#solve") == "Choose two places first."

    set_disabled(page, "#solve", False)
    assert tip_of(page, "#solve") is None


def test_a_tip_on_screen_leaves_when_its_title_is_cleared(page):
    set_title(page, "#counter", "1,000 words · 12 paragraphs")
    page.hover("#counter")
    page.wait_for_selector("#ui-tip.is-visible")

    set_title(page, "#counter", "")
    assert "is-visible" not in page.get_attribute("#ui-tip", "class")


def test_the_words_after_the_colon_become_the_icons_description(page):
    # The name keeps the part before the colon; the explanation after it used
    # to be dropped for anyone not hovering. It is the description now, and it
    # follows the title the same way the name does.
    set_title(page, "#named", "Fullscreen: show this map alone")
    assert page.eval_on_selector(
        "#named", "node => node.getAttribute('aria-description')") == "show this map alone"
    set_title(page, "#named", "Pause")
    assert page.eval_on_selector(
        "#named", "node => node.getAttribute('aria-description')") is None


@pytest.mark.parametrize('selector,name', [('#look', 'Map look'), ('#amount', 'Amount')])
def test_loading_hints_preserve_native_control_names(page, selector, name):
    set_disabled(page, selector, True, 'Waiting for the saved world.')
    assert label_of(page, selector) is None
    assert page.get_by_label(name, exact=True).count() == 1
    set_disabled(page, selector, False)
    assert label_of(page, selector) is None
    assert tip_of(page, selector) is None


def test_clearing_a_generated_icon_title_releases_only_its_own_name(page):
    set_title(page, '#named', 'Play: Start the preview')
    set_title(page, '#named', '')
    assert label_of(page, '#named') is None
    assert page.locator('#named').get_attribute('aria-description') is None
    set_title(page, '#named', 'Play: Start the preview')
    page.locator('#named').evaluate("el=>el.setAttribute('aria-label','Authored name')")
    set_title(page, '#named', '')
    assert label_of(page, '#named') == 'Authored name'


def test_an_icon_only_aid_says_its_name_above_what_it_does(page):
    """Map aids show no words (the owner, 16 October 2026); the tip leads
    with the name, and a title rewritten later keeps it."""
    title_taken(page, "#aid")
    page.hover("#aid")
    page.wait_for_selector("#ui-tip.is-visible")
    assert page.text_content("#ui-tip > strong") == "Rivers"
    assert page.text_content("#ui-tip") == "RiversShow or hide the rivers"
    page.evaluate("document.getElementById('aid').title = 'Rivers are hidden'")
    page.wait_for_function("document.getElementById('ui-tip').textContent.endsWith('hidden')")
    assert page.text_content("#ui-tip > strong") == "Rivers"
    assert page.get_attribute("#aid", "aria-label") == "Rivers"


def test_pointer_reflow_cannot_cancel_the_next_controls_pending_tip(page):
    page.hover('#aid')
    page.wait_for_selector('#ui-tip.is-visible')
    # Disabled/reflowed controls may not emit pointer-out. A queued move
    # from that control must use the newest pointer and tooltip owner.
    page.evaluate("""() => {
      const old=document.getElementById('aid'), next=document.getElementById('authored');
      old.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,clientX:0,clientY:0}));
      const r=next.getBoundingClientRect();
      next.dispatchEvent(new PointerEvent('pointerover',{bubbles:true,relatedTarget:old}));
      next.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,
        clientX:r.x+r.width/2,clientY:r.y+r.height/2}));
    }""")
    page.wait_for_function("""() => {
      const tip=document.getElementById('ui-tip');
      return tip?.classList.contains('is-visible') && tip.textContent==='Authored tip';
    }""")


def test_native_picker_keeps_value_specific_help_and_explains_its_other_options(page):
    page.eval_on_selector("#look", """select => {
        select.dataset.tip = 'Choose the colours used to draw the map.';
        select.add(new Option('Natural'));
        select.add(new Option('Relief'));
        select.options[1].title = 'Shade hills according to their elevation.';
        window.AtlasUiHints.instance.refresh();
        select.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    }""")
    options = page.locator("#look option")
    assert options.nth(0).get_attribute("title") == "Choose Natural. Choose the colours used to draw the map."
    assert options.nth(1).get_attribute("title") == "Shade hills according to their elevation."
    page.eval_on_selector("#look", """select => {
        select.dataset.tip = 'Choose the printed map colours.';
        select.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    }""")
    assert options.nth(0).get_attribute("title") == "Choose Natural. Choose the printed map colours."
    assert options.nth(1).get_attribute("title") == "Shade hills according to their elevation."
    page.eval_on_selector("#look", """select => {
        window.AtlasInterfaceLanguage = {t: (key, values) =>
          key === 'Shade hills according to their elevation.' ? 'Schattiert Hügel nach ihrer Höhe.'
            : key.replace(/\\{(\\w+)\\}/g, (_, name) => values[name])};
        select.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    }""")
    assert options.nth(1).get_attribute("title") == "Schattiert Hügel nach ihrer Höhe."
    page.eval_on_selector("#look", """select => {
        delete window.AtlasInterfaceLanguage;
        select.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    }""")
    assert options.nth(1).get_attribute("title") == "Shade hills according to their elevation."



def test_keyboard_tooltip_supplements_the_controls_existing_accessible_description(page):
    page.eval_on_selector("#authored", """el => {
        const note = document.createElement('p');
        note.id = 'job-note';
        note.textContent = 'Job complete.';
        el.after(note);
        el.setAttribute('aria-describedby', note.id);
    }""")
    page.locator("#counter").focus()
    page.keyboard.press("Tab")
    from playwright.sync_api import expect

    button = page.locator("#authored")
    expect(button).to_be_focused()
    expect(button).to_have_accessible_name("Authored")
    expect(button).to_have_accessible_description("Job complete. Authored tip")
    page.keyboard.press("Tab")
    expect(button).to_have_attribute("aria-describedby", "job-note")


def test_a_name_that_is_a_sentence_is_the_tip_itself(page):
    """It read "Show the options for You have not tried 11 of 11 tools. Show them.." """
    said = "() => [...document.querySelectorAll('.ui-tip, [role=tooltip]')].map(tip => tip.textContent).join('|')"
    page.hover("#untried")
    page.wait_for_function(f"() => ({said})().includes('11 tools')")
    assert "Show the options for You" not in page.evaluate(said)
    page.hover("#options")
    page.wait_for_function(f"() => ({said})().includes('Show the options for Compare.')")
