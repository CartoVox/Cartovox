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
    assert manage.locator("#manuscript-trash-open").count() == 1
    assert page.locator('#manuscript-side-tabs #manuscript-trash-open[data-side-tab="trash"]').count() == 0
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
    assert tabs.count() == 6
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
