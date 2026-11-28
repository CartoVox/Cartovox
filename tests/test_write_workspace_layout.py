"""Browser contracts for the sheet-first Write workspace.

The manuscript toolbar has three labelled groups: Chapter tools beside
the chapter's name, Format (the marks a writer
uses constantly and a Format menu for the rest), Book tools. Everything
rarer than a mark is one popover away but still named and still there. The
column's Book group keeps the selector and a Manage menu; with no book yet
the ways in stand open instead. The original panel tabs stay visible above
the toolbar. The save state is shown in one place,
the status line under the page.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    script_errors = []
    page.on("pageerror", lambda error: script_errors.append(str(error)))
    page.set_default_timeout(5000)
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', markup)
    markup = re.sub(r"<script\b[^>]*>.*?</script>", "", markup, flags=re.S)
    markup = re.sub(r"<link\b[^>]*>", "", markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    page.add_script_tag(path=str(WEB / "workspace-assets.js"))
    page.evaluate("""() => AtlasWorkspaceAssets.create({document}).ensure('manuscript')""")
    for path in styles:
        page.add_style_tag(content=(WEB / path.lstrip("/")).read_text())
    page.add_style_tag(content="""
      *, *::before, *::after { animation: none !important; transition: none !important; }
    """)
    page.evaluate("""() => {
      document.body.dataset.activeWorkspace = 'write';
      document.querySelectorAll('.tab-view').forEach(view =>
        view.classList.toggle('active', view.id === 'tab-manuscript'));
      // A chapter is open: manuscript.js reveals the workspace and fills the
      // heading. The fixture stands that up without the controller.
      document.getElementById('manuscript-empty').classList.add('hidden');
      document.getElementById('manuscript-workspace').classList.remove('hidden');
      document.getElementById('manuscript-format').classList.remove('hidden');
      document.getElementById('manuscript-title').textContent = 'Prologue';
      document.getElementById('manuscript-words').textContent = '95 words';
      // The panel's own controls own its state; the fixture mimics them.
      const side = document.getElementById('manuscript-side');
      const tabs = document.getElementById('manuscript-side-tabs');
      tabs.addEventListener('click', event => {
        const button = event.target.closest('[data-side-tab]');
        if (!button) return;
        tabs.querySelectorAll('[data-side-tab]').forEach(other =>
          other.setAttribute('aria-selected', String(other === button)));
        side.classList.remove('hidden');
      });
      document.getElementById('manuscript-side-close').addEventListener(
        'click', () => side.classList.add('hidden'));
    }""")
    page.add_script_tag(path=str(WEB / "write-workspace.js"))
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert page.locator("#write-strip").count() == 1, {
        "errors": script_errors,
        "module": page.evaluate("typeof AtlasWriteWorkspace"),
    }
    yield page
    page.close()


def _rect(page, selector):
    return page.locator(selector).first.evaluate(
        "el => { const r=el.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }")


def _settle(page):
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")


def _write_state(page, state):
    """What manuscript.js writes once it has rendered."""
    page.evaluate(f"document.getElementById('tab-manuscript').dataset.writeState = '{state}'")
    _settle(page)


def test_the_toolbar_fits_one_line_on_desktop(page):
    strip = _rect(page, "#write-strip")
    assert strip["height"] <= 64
    # Identity, marks, the two menus and Save, in order.
    assert page.evaluate("""() => [...document.getElementById('write-strip').children]
      .map(el => el.id || el.className.toString().split(' ')[0])""") == [
        "manuscript-heading", "write-chapter-menu", "manuscript-format",
        "write-book-menu", "manuscript-save"]
    # The old second row is the strip's marks area now, not a row of its own.
    assert page.locator("#manuscript-format").evaluate(
        "el => el.parentElement.id") == "write-strip"
    # Three groups, each named where it is opened and named again for a
    # screen reader: Chapter tools, Format, Book tools.
    assert [page.locator(f"#{menu} > summary").inner_text() for menu in (
        "write-chapter-menu", "write-more", "write-book-menu")] == [
        "Chapter tools", "Format", "Book tools"]
    assert page.locator("#manuscript-format").get_attribute("aria-label") == "Format"
    for menu, label in (("write-chapter-menu", "Chapter tools"),
                        ("write-more", "Format"), ("write-book-menu", "Book tools")):
        assert page.locator(f"#{menu} .write-menu-body").get_attribute(
            "aria-label") == label, menu


def test_the_marks_a_writer_uses_stay_out_of_the_menu(page):
    # Nine marks, the Suggest switch and the More menu, and every one of them
    # still inside the container whose delegated listener runs the command.
    marks = page.locator("#manuscript-format > *")
    assert marks.count() == 11
    assert page.locator("#write-more").evaluate(
        "el => el.parentElement.id") == "manuscript-format"
    for name in ("bold", "italic", "heading", "quote", "list", "scene", "link",
                 "suggest", "undo", "redo"):
        assert page.locator(
            f'#manuscript-format > [data-format="{name}"]').count() == 1, name
    # The rest of the formatting is one popover away in Format, not gone.
    more = page.locator("#write-more .write-menu-body")
    for control in ("manuscript-link-edit",):
        assert more.locator(f"#{control}").count() == 1, control
    for name in ("heading1", "heading3", "paragraph", "numbered", "break",
                 "align-left", "pagebreak", "indent", "style-verse"):
        assert more.locator(f'[data-format="{name}"]').count() == 1, name
    # What is used on the chapter while writing it -- a note, a sprint, the
    # lenses -- is a chapter tool, not formatting. Each is bound by its id,
    # so it may leave the format row's delegated listener.
    chapter = page.locator("#write-chapter-menu .write-menu-body")
    for control in ("manuscript-figure", "manuscript-note-add-toolbar", "manuscript-sprint-toggle",
                    "manuscript-shortcuts-open"):
        assert chapter.locator(f"#{control}").count() == 1, control
        assert more.locator(f"#{control}").count() == 0, control
    surface = (WEB / "manuscript-surface.js").read_text(encoding="utf-8")
    assert "listen(el('manuscript-note-add-toolbar'), 'click'" in surface
    assert 'data-tool="note"' not in surface


def test_the_page_has_a_status_line_under_it(page):
    """Counts on the left, the view controls on the right, under the page.

    The zoom was three clicks deep in the Style panel, which is where nobody
    looks for it, and the word count was competing with the chapter's name
    for room on the strip.
    """
    status = page.locator("#write-status")
    assert status.count() == 1
    for control in ("manuscript-words", "manuscript-session"):
        assert status.locator(f"#{control}").count() == 1, control
    for control in ("manuscript-zoom-out", "manuscript-zoom-value",
                    "manuscript-zoom-in", "manuscript-zoom-reset",
                    "manuscript-focus-toggle"):
        assert status.locator(f"#{control}").count() == 1, control
        assert page.locator(f"#{control}").is_visible(), control
    # Text width is not here: every [data-style-key] control is run by one
    # delegated listener on the style form, and a select moved out of it
    # would look right and save nothing.
    assert status.locator("[data-style-key]").count() == 0
    # Under the page, not inside it: the prose scrolls, the line does not.
    pane = _rect(page, "#manuscript-editor-pane")
    bar = _rect(page, "#write-status")
    assert bar["y"] >= pane["y"] + pane["height"] - 1
    assert page.locator("#write-status").evaluate(
        "el => el.previousElementSibling.id") == "manuscript-editor-pane"
    # The row the zoom left behind takes none of its own height.
    assert page.locator(".manuscript-zoom-row").evaluate(
        "el => getComputedStyle(el).display") == "none"


def test_no_sheet_number_is_stamped_over_the_status_line(page):
    # The survey design used to print "SHEET 11 · MANUSCRIPT" in the tab's
    # bottom-right corner, over the zoom. The numbering is gone (user,
    # 2026-10-02: "its unwanted and doesnt help"), and the zoom keeps the
    # line's own right margin.
    content = page.locator("#tab-manuscript").evaluate(
        "el => getComputedStyle(el, '::after').content")
    assert content in ("none", "normal"), content
    tab = _rect(page, "#tab-manuscript")
    for control in ("manuscript-zoom-reset", "manuscript-zoom-in"):
        box = _rect(page, f"#{control}")
        assert box["x"] + box["width"] <= tab["x"] + tab["width"], control


def test_a_menu_trigger_carries_one_caret(page):
    # survey-sheet.css draws a chevron on every summary in the app; on these it
    # sat on the label, so the button showed two arrows at once.
    for menu in ("write-chapter-menu", "write-book-menu", "write-more"):
        marks = page.locator(f"#{menu} > summary").evaluate(
            """el => ['::before', '::after'].map(
                 part => getComputedStyle(el, part).content)""")
        assert marks[0] == "none", (menu, marks)
        assert marks[1] not in ("none", ""), (menu, marks)


BOOK_MANAGEMENT = ("manuscript-new-book", "manuscript-import-book",
                   "manuscript-import-scrivener", "manuscript-rename-book",
                   "manuscript-delete-book")


def test_the_book_is_read_from_the_strip_and_managed_from_its_group(page):
    # Ways of looking at the whole book sit above the page they act on.
    book = page.locator("#write-book-menu .write-menu-body")
    for control in ("manuscript-read-toggle", "manuscript-outline-toggle",
                    "manuscript-insights-toggle", "manuscript-export"):
        assert book.locator(f"#{control}").count() == 1, control
    # Delta V5: with a book open, making, importing, renaming and trashing
    # books is one Book group in the column -- the selector and its Manage
    # menu -- so the chapter list rises to just under the selector. The
    # buttons are the same buttons, moved, ids and names intact.
    _write_state(page, "writing")
    group = page.locator("#write-rail-book")
    assert group.get_attribute("role") == "group"
    assert group.get_attribute("aria-label") == "Book"
    assert group.locator("#manuscript-book-select").count() == 1
    manage = page.locator("#write-rail-book-menu")
    assert manage.locator("> summary").inner_text() == "Manage"
    for control in BOOK_MANAGEMENT:
        assert manage.locator(f"#{control}").count() == 1, control
        assert not page.locator(f"#{control}").is_visible(), control
    manage.locator("> summary").click()
    for control in BOOK_MANAGEMENT:
        assert page.locator(f"#{control}").is_visible(), control
    assert [page.locator(f"#{control}").inner_text() for control in BOOK_MANAGEMENT] == [
        "New book", "Import book", "Import Scrivener", "Rename", "Trash book"]
    # Trash book is last, in the danger ink Move to trash carries.
    assert page.locator("#manuscript-delete-book").evaluate(
        "el => getComputedStyle(el).color") == page.locator(
        "#manuscript-delete-chapter").evaluate("el => getComputedStyle(el).color")
    manage.locator("> summary").click()
    rail = page.locator("#tab-manuscript .manuscript-rail")
    assert rail.locator("#manuscript-chapter-list").count() == 1
    assert rail.locator("#manuscript-new-chapter").count() == 1
    assert rail.locator("#manuscript-trash-open").count() == 0
    assert page.locator('#manuscript-side-tabs #manuscript-trash-open[data-side-tab="trash"]').count() == 1
    # The chapter list starts under the selector now. It was 248 px down the
    # column with five book chips above it (and 387 before the first
    # workspace pass); one row of selector and menu leaves it at 160.
    rail_box = _rect(page, "#tab-manuscript .manuscript-rail")
    list_box = _rect(page, "#manuscript-chapter-list")
    assert list_box["y"] - rail_box["y"] <= 160
    assert page.locator(".write-emptied").count() >= 1


def test_with_no_book_the_ways_in_stand_open(page):
    """A first book is not something to look for in a menu.

    The 2026-09-18 round put Import behind a menu and the writer read it as
    a feature removed. With no book (or no world) the group's buttons stand
    open under the selector; Rename and Trash book wait for a book.
    """
    for state in ("no-world", "no-book"):
        _write_state(page, state)
        manage = page.locator("#write-rail-book-menu")
        assert manage.evaluate("el => el.open"), state
        assert not manage.locator("> summary").is_visible(), state
        for control in ("manuscript-new-book", "manuscript-import-book",
                        "manuscript-import-scrivener"):
            assert page.locator(f"#{control}").is_visible(), (state, control)
        for control in ("manuscript-rename-book", "manuscript-delete-book"):
            assert not page.locator(f"#{control}").is_visible(), (state, control)
        # A click elsewhere, or Escape, does not fold the way in away.
        page.locator("#manuscript-title").click()
        page.keyboard.press("Escape")
        assert manage.evaluate("el => el.open"), state
        # And nothing in the column is brass: the desk carries the one
        # primary action for this state.
        assert page.locator("#tab-manuscript .manuscript-rail .btn-primary").count() == 0
    # A book arrives: the buttons fold into Manage.
    _write_state(page, "writing")
    assert not page.locator("#write-rail-book-menu").evaluate("el => el.open")
    assert not page.locator("#manuscript-new-book").is_visible()


def test_while_writing_nothing_is_brass_and_save_state_is_shown_once(page):
    # The page is the work: no primary button in the column or on the strip.
    _write_state(page, "writing")
    assert page.locator("#tab-manuscript .manuscript-rail .btn-primary").count() == 0
    assert page.locator("#write-strip .btn-primary").count() == 0
    assert "btn-primary" not in page.locator("#manuscript-save").get_attribute("class")
    # The save state has one home: the status line, after the counts.
    status = page.locator("#manuscript-status")
    assert status.evaluate("el => el.parentElement.classList.contains('write-status-counts')")
    assert page.locator("#write-strip #manuscript-status").count() == 0
    # The empty desk is where the brass is.
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'class="btn btn-primary manuscript-empty-action"' in index
    controller = (WEB / "manuscript.js").read_text(encoding="utf-8")
    for state in ("'no-world'", "'no-book'", "'no-chapter'", "'writing'"):
        assert state in controller, state
    assert "action: 'resume'" in controller


def test_functional_text_is_body_size_in_comfortable_and_tighter_in_compact(page):
    """Use the author's compact shared type scale without shrinking the
    writing desk's established control hit areas."""
    controls = ('#manuscript-format > [data-format="bold"]', "#write-more > summary",
                "#write-chapter-menu > summary", "#write-book-menu > summary",
                "#write-panel-toggle", "#manuscript-save")
    under = ("#manuscript-focus-toggle", "#manuscript-zoom-in", "#manuscript-zoom-reset")

    def measure(selector):
        return page.locator(selector).evaluate(
            "el => [parseFloat(getComputedStyle(el).fontSize), el.getBoundingClientRect().height]")

    for selector in controls:
        size, height = measure(selector)
        assert size == 13 and 32 <= height <= 34, (selector, size, height)
    for selector in under:
        size, height = measure(selector)
        assert size == 13 and 30 <= height <= 32, (selector, size, height)
    page.evaluate("document.documentElement.dataset.uiDensity = 'compact'")
    _settle(page)
    for selector in controls:
        size, height = measure(selector)
        assert size == 12 and height <= 30, (selector, size, height)
    for selector in under:
        size, height = measure(selector)
        assert size == 12 and height <= 26, (selector, size, height)
    page.evaluate("delete document.documentElement.dataset.uiDensity")
    # The strip still holds one line at 1440 in Comfortable.
    assert _rect(page, "#write-strip")["height"] <= 64


def test_both_doors_into_a_book_stand_next_to_what_they_fill(page):
    rail = page.locator("#tab-manuscript .manuscript-rail")
    # A whole manuscript is a book, so its door is beside New book.
    assert rail.locator("#manuscript-import-book").count() == 1
    assert page.locator("#manuscript-import-book").is_visible()
    # One file is a chapter, so its door is beside Add chapter.
    actions = page.locator("#tab-manuscript .manuscript-chapter-actions")
    assert actions.locator("#manuscript-new-chapter").count() == 1
    assert actions.locator("#manuscript-import-writing").count() == 1
    # And both of those follow the list rather than sinking to the foot of
    # the window: the column's spare height belongs under them.
    chapters = _rect(page, "#manuscript-chapter-list")
    add = _rect(page, "#manuscript-new-chapter")
    assert 0 <= add["y"] - (chapters["y"] + chapters["height"]) <= 28
    trash = _rect(page, "#manuscript-trash-open")
    assert trash["y"] + trash["height"] < _rect(
        page, "#tab-manuscript .manuscript-rail")["height"] - 40


def test_the_chapter_can_be_acted_on_from_its_own_title(page):
    # Renaming, reordering, restoring and trashing the chapter were only at
    # the foot of a panel that had to be opened first. They are one click
    # from the title now, and Move to trash is among them.
    menu = page.locator("#write-chapter-menu .write-menu-body")
    for control in ("manuscript-rename-chapter", "manuscript-duplicate-chapter",
                    "manuscript-move-up", "manuscript-move-down",
                    "manuscript-history", "manuscript-delete-chapter"):
        assert menu.locator(f"#{control}").count() == 1, control
    page.locator("#write-chapter-menu > summary").click()
    assert page.locator("#manuscript-delete-chapter").is_visible()
    assert page.locator("#manuscript-delete-chapter").inner_text() == "Move to trash"
    # It opens under the title it acts on, not off the left edge.
    title = _rect(page, ".manuscript-heading")
    body = _rect(page, "#write-chapter-menu .write-menu-body")
    assert body["x"] >= 0
    assert body["y"] >= title["y"]
    page.locator("#write-chapter-menu > summary").click()
    # The panel row they left behind takes none of its own height.
    assert page.locator(".manuscript-plan-actions").evaluate(
        "el => getComputedStyle(el).display") == "none"


def test_the_panel_is_switched_in_one_place(page):
    # Head buttons that duplicate the panel's own tabs are gone.
    for control in ("manuscript-plan-toggle", "manuscript-side-toggle",
                    "manuscript-search-toggle", "manuscript-style-toggle", "manuscript-draft-toggle"):
        assert page.locator(f"#{control}").count() == 0, control
    tabs = page.locator("#manuscript-side-tabs [data-side-tab]")
    assert tabs.count() == 7
    assert page.locator('#write-panel-bar #manuscript-side-tabs').count() == 1
    assert all(button.is_visible() for button in tabs.all())
    toggle = page.locator("#write-panel-toggle")
    assert toggle.text_content() == "Chapter panel"
    assert toggle.inner_text().lower() == 'panel'
    assert toggle.get_attribute('aria-label') == 'Chapter panel'
    assert toggle.locator('use').get_attribute('href') == '#i-chevron'
    assert toggle.bounding_box()['width'] > 32
    assert toggle.get_attribute("aria-pressed") == "false"
    toggle.click()
    assert page.locator("#manuscript-side").is_visible()
    assert toggle.get_attribute("aria-pressed") == "true"
    # The panel's tabs still switch it, and the strip says where it points.
    page.locator('#manuscript-side-tabs [data-side-tab="insights"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert toggle.text_content() == "Insights panel"
    # One press closes whatever tab it is on, including tabs the old head
    # buttons never covered.
    toggle.click()
    assert not page.locator("#manuscript-side").is_visible()


def test_a_menu_closes_when_it_is_used(page):
    # The control chosen often puts something else on screen; a popover left
    # open sits over it.
    page.locator("#write-book-menu > summary").click()
    assert page.locator("#write-book-menu").evaluate("el => el.open")
    page.locator("#manuscript-read-toggle").click()
    assert not page.locator("#write-book-menu").evaluate("el => el.open")
    # One at a time, and a click elsewhere closes them.
    page.locator("#write-more > summary").click()
    page.locator("#write-book-menu > summary").click()
    assert not page.locator("#write-more").evaluate("el => el.open")
    page.locator("#manuscript-title").click()
    assert not page.locator("#write-book-menu").evaluate("el => el.open")
    # Lenses is a direct reading menu; opening it closes Chapter tools.
    page.locator("#write-chapter-menu > summary").click()
    page.locator("#manuscript-lens-menu > summary").click()
    assert not page.locator("#write-chapter-menu").evaluate("el => el.open")
    page.evaluate("""() => document.dispatchEvent(
      new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))""")
    assert not page.locator("#write-chapter-menu").evaluate("el => el.open")
    _settle(page)
    assert not page.locator("#manuscript-lens-menu").evaluate("el => el.open")
    page.locator("#write-chapter-menu > summary").click()
    assert not page.locator("#manuscript-lens-menu").evaluate("el => el.open")
    # The column's Manage menu is one of them: opening it closes the strip's.
    _write_state(page, "writing")
    page.locator("#write-more > summary").click()
    page.locator("#write-rail-book-menu > summary").click()
    assert not page.locator("#write-more").evaluate("el => el.open")
    assert page.locator("#write-rail-book-menu").evaluate("el => el.open")
    page.locator("#manuscript-title").click()
    assert not page.locator("#write-rail-book-menu").evaluate("el => el.open")


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 720), (390, 844), (390, 480)])
def test_lenses_open_directly_above_the_status_line(page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    _write_state(page, "writing")
    page.locator("#manuscript-lens-menu > summary").click()
    _settle(page)
    body = _rect(page, "#manuscript-lens-menu > div")
    handle = _rect(page, "#manuscript-lens-menu > summary")
    assert body["y"] >= 0 and body["y"] + body["height"] <= handle["y"] + 1
    assert body["x"] >= 0 and body["x"] + body["width"] <= width
    page.locator("#manuscript-lens-passive").check()
    assert page.locator("#manuscript-lens-passive").is_checked()
    assert page.locator("#manuscript-lens-menu").evaluate("el => el.open")
    assert not page.locator("#write-chapter-menu").evaluate("el => el.open")
    page.locator("#manuscript-lens-menu > summary").click()
    _settle(page)
    assert not page.locator("#manuscript-lens-passive").is_visible()


def test_every_menu_stays_on_screen_at_every_width(page):
    for width, height in ((1440, 900), (1280, 720), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
        _write_state(page, "writing")
        for menu in ("write-more", "write-book-menu", "write-chapter-menu",
                     "write-rail-book-menu"):
            page.evaluate(f"document.getElementById('{menu}').open = true")
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
            box = _rect(page, f"#{menu} .write-menu-body")
            assert box["x"] >= 0, (menu, width)
            assert box["x"] + box["width"] <= width + 1, (menu, width)
            assert box["y"] >= 0 and box["y"] + box["height"] <= height + 1, (menu, width)
            page.evaluate(f"document.getElementById('{menu}').open = false")
    page.set_viewport_size({"width": 1440, "height": 900})


def test_workspace_assets_load_after_the_controller_they_rehome():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    for script in ("manuscript.js", "manuscript-panels.js", "app.js"):
        assert index.index(f'src="{script}"') < index.index('src="write-workspace.js"'), script
    assert index.index('href="/write-workspace.css"') > index.index('href="/create-workspace.css"')
    shell = (WEB / "write-workspace.js").read_text(encoding="utf-8")
    # The strip presses the panel's own controls rather than storing state.
    assert "node('manuscript-side-close')?.click()" in shell
    assert "[data-side-tab=" in shell


@pytest.mark.parametrize('width', [720, 1024, 1440, 1920])
def test_panel_toggle_has_a_visible_label_and_respects_density(page, width):
    page.set_viewport_size({'width': width, 'height': 900})
    toggle = page.locator('#write-panel-toggle')
    for density, expected_height in [('comfortable', 32), ('compact', 28)]:
        page.evaluate('value => {document.documentElement.dataset.uiDensity = value;}', density)
        _settle(page)
        assert 'panel' in toggle.inner_text().lower()
        if width > 1520:
            assert 'Chapter' in toggle.inner_text()
        rect = toggle.bounding_box()
        assert rect['height'] == expected_height
        assert 0 <= rect['x'] and rect['x'] + rect['width'] <= width
        toggle.click()
        assert page.locator('#manuscript-side').is_visible()
        toggle.click()
        assert not page.locator('#manuscript-side').is_visible()


def test_lenses_are_reachable_directly_and_menu_shortcuts_are_visible(page):
    _write_state(page, 'writing')
    assert page.locator('#write-status #manuscript-lens-menu').count() == 1
    assert page.locator('#manuscript-lens-menu > summary').is_visible()
    page.locator('#write-chapter-menu > summary').click()
    for control in ('manuscript-note-add-toolbar', 'manuscript-darling-keep-toolbar',
                    'manuscript-placeholder-toolbar'):
        assert page.locator(f'#{control} kbd').count() == 1, page.locator(f'#{control}').evaluate('el => el.outerHTML')
        assert 'Ctrl/Cmd' in page.locator(f'#{control} kbd').inner_text()
    assert page.locator('#write-chapter-menu #manuscript-shortcuts-open').is_visible()


@pytest.mark.parametrize('width', [390, 1440])
def test_question_mark_opens_shortcuts_without_capturing_prose_or_fields(page, width):
    page.set_viewport_size({'width': width, 'height': 900})
    for name in ('manuscript-design.js', 'prose-analysis.js', 'manuscript-text.js',
                 'shared-helpers.js', 'manuscript-tools.js'):
        page.add_script_tag(path=str(WEB / name))
    page.evaluate("""() => {
      const tools = AtlasManuscriptTools.create({view:{chapter:{}}, editor:{}, hub:{},
        ids:{shortcutsOpen:'manuscript-shortcuts-open', shortcutsClose:'manuscript-shortcuts-close',
             shortcutsDialog:'manuscript-shortcuts-dialog'},
        deps:{document,escapeHtml:String}, el:id => document.getElementById(id),
        listen:(node,event,fn) => node?.addEventListener(event,fn), setHtml() {},
      });
      tools.bindTools();
    }""")
    page.locator('#manuscript-title').click()
    page.keyboard.press('?')
    dialog = page.locator('#manuscript-shortcuts-dialog')
    assert dialog.is_visible()
    assert 'Shift + D' in dialog.inner_text() and 'Shift + X' in dialog.inner_text()
    assert dialog.evaluate('el => el.scrollWidth <= el.clientWidth')
    page.locator('#manuscript-shortcuts-close').click()
    page.evaluate("""() => {
      const field = document.createElement('input'); field.id = 'shortcut-field-probe';
      const prose = document.createElement('div'); prose.id = 'shortcut-prose-probe'; prose.contentEditable = 'true';
      document.body.append(field, prose);
    }""")
    for selector in ('#shortcut-field-probe', '#shortcut-prose-probe'):
        page.locator(selector).evaluate("el => el.focus()")
        page.keyboard.press('?')
        assert not dialog.is_visible()
