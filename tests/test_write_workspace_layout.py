"""Browser contracts for the sheet-first Write workspace.

The manuscript is the page and its chrome is one line. The marks a writer
uses constantly stay on the strip; everything rarer is one popover away but
still named and still there. Making a book stays in plain sight in the
column; the chapter's own actions move up beside its title. The side panel's
own tabs are the only panel switch, so nothing is offered twice.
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


def test_the_chrome_above_the_page_is_one_line(page):
    strip = _rect(page, "#write-strip")
    assert strip["height"] <= 64
    # Identity, marks, the two menus, the panel toggle and Save, in order.
    assert page.evaluate("""() => [...document.getElementById('write-strip').children]
      .map(el => el.id || el.className.toString().split(' ')[0])""") == [
        "manuscript-heading", "write-chapter-menu", "manuscript-format",
        "write-book-menu", "write-panel-toggle", "manuscript-save"]
    # The old second row is the strip's marks area now, not a row of its own.
    assert page.locator("#manuscript-format").evaluate(
        "el => el.parentElement.id") == "write-strip"


def test_the_marks_a_writer_uses_stay_out_of_the_menu(page):
    # Nine marks and the More menu, and every one of them still inside the
    # container whose delegated listener runs the command.
    marks = page.locator("#manuscript-format > *")
    assert marks.count() == 10
    assert page.locator("#write-more").evaluate(
        "el => el.parentElement.id") == "manuscript-format"
    for name in ("bold", "italic", "heading", "quote", "list", "scene", "link",
                 "undo", "redo"):
        assert page.locator(
            f'#manuscript-format > [data-format="{name}"]').count() == 1, name
    # Everything else the old toolbar carried is one popover away, not gone.
    more = page.locator("#write-more .write-menu-body")
    for control in ("manuscript-link-edit", "manuscript-note-add-toolbar",
                    "manuscript-sprint-toggle",
                    "manuscript-shortcuts-open", "manuscript-lens-menu",
                    "manuscript-figure"):
        assert more.locator(f"#{control}").count() == 1, control
    for name in ("heading1", "heading3", "paragraph", "numbered", "break",
                 "align-left", "pagebreak", "indent", "style-verse"):
        assert more.locator(f'[data-format="{name}"]').count() == 1, name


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


def test_the_status_line_ends_before_the_sheet_folio(page):
    # The survey design prints "SHEET 11 · MANUSCRIPT" 18px in from the tab's
    # bottom-right corner at z-index 5 — over anything underneath. That is
    # where the status line now is, and the folio was printing across the
    # zoom: the minus and plus vanished into the middle of the stamp.
    folio = page.locator("#tab-manuscript").evaluate(
        "el => getComputedStyle(el, '::after').width")
    assert folio.endswith("px"), folio
    width = float(folio[:-2])
    assert width > 40, folio
    tab = _rect(page, "#tab-manuscript")
    for control in ("manuscript-zoom-reset", "manuscript-zoom-in"):
        box = _rect(page, f"#{control}")
        assert box["x"] + box["width"] <= tab["x"] + tab["width"] - 18 - width, control


def test_a_menu_trigger_carries_one_caret(page):
    # survey-sheet.css draws a chevron on every summary in the app; on these it
    # sat on the label, so the button showed two arrows at once.
    for menu in ("write-chapter-menu", "write-book-menu", "write-more"):
        marks = page.locator(f"#{menu} > summary").evaluate(
            """el => ['::before', '::after'].map(
                 part => getComputedStyle(el, part).content)""")
        assert marks[0] == "none", (menu, marks)
        assert marks[1] not in ("none", ""), (menu, marks)


def test_the_book_is_read_from_the_strip_and_made_in_the_column(page):
    # Ways of looking at the whole book sit above the page they act on.
    book = page.locator("#write-book-menu .write-menu-body")
    for control in ("manuscript-read-toggle", "manuscript-outline-toggle",
                    "manuscript-insights-toggle", "manuscript-export"):
        assert book.locator(f"#{control}").count() == 1, control
    # Making, importing and managing a book is how a writer starts, so it
    # stays visible in the column beside the selector rather than in a menu.
    rail = page.locator("#tab-manuscript .manuscript-rail")
    for control in ("manuscript-new-book", "manuscript-import-writing",
                    "manuscript-rename-book", "manuscript-delete-book"):
        assert rail.locator(f"#{control}").count() == 1, control
        assert page.locator(f"#{control}").is_visible(), control
    assert rail.locator("#manuscript-book-select").count() == 1
    assert rail.locator("#manuscript-chapter-list").count() == 1
    assert rail.locator("#manuscript-new-chapter").count() == 1
    assert rail.locator("#manuscript-trash-open").count() == 1
    # The chapter list still starts near the top of its column. 248, not
    # 240: the type scale (Delta V5) set the column's 17px title at 18px and
    # its spacing on the grid, which moved the list 2px; still one screenful
    # of book controls above it, not a second one.
    rail_box = _rect(page, "#tab-manuscript .manuscript-rail")
    list_box = _rect(page, "#manuscript-chapter-list")
    assert list_box["y"] - rail_box["y"] <= 248
    assert page.locator(".write-emptied").count() >= 1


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
    # The four head buttons that duplicated the panel's own tabs are gone.
    for control in ("manuscript-plan-toggle", "manuscript-side-toggle",
                    "manuscript-search-toggle", "manuscript-style-toggle"):
        assert not page.locator(f"#{control}").is_visible(), control
    tabs = page.locator("#manuscript-side-tabs [data-side-tab]")
    assert tabs.count() == 6
    toggle = page.locator("#write-panel-toggle")
    assert toggle.text_content() == "Chapter panel"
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
    # A nested menu inside More is a choice being made, not a choice made.
    page.locator("#write-more > summary").click()
    page.locator("#manuscript-lens-menu > summary").click()
    assert page.locator("#write-more").evaluate("el => el.open")
    page.evaluate("""() => document.dispatchEvent(
      new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))""")
    assert not page.locator("#write-more").evaluate("el => el.open")


def test_every_menu_stays_on_screen_at_every_width(page):
    for width, height in ((1440, 900), (1280, 720), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
        for menu in ("write-more", "write-book-menu", "write-chapter-menu"):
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
