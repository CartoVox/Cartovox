"""Browser contracts for the sheet-first Write workspace.

The manuscript is the page and its chrome is one line. The marks a writer
uses constantly stay on the strip; everything rarer is one popover away. The
book's once-per-book actions leave the chapter column. The side panel's own
tabs are the only panel switch, so nothing is offered twice.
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
        "manuscript-heading", "manuscript-format",
        "write-book-menu", "write-panel-toggle", "manuscript-save"]
    # The old second row is the strip's marks area now, not a row of its own.
    assert page.locator("#manuscript-format").evaluate(
        "el => el.parentElement.id") == "write-strip"


def test_the_marks_a_writer_uses_stay_out_of_the_menu(page):
    # Seven marks and the More menu, and every one of them still inside the
    # container whose delegated listener runs the command.
    marks = page.locator("#manuscript-format > *")
    assert marks.count() == 8
    assert page.locator("#write-more").evaluate(
        "el => el.parentElement.id") == "manuscript-format"
    for name in ("bold", "italic", "heading", "quote", "list", "scene", "link"):
        assert page.locator(
            f'#manuscript-format > [data-format="{name}"]').count() == 1, name
    # Everything else the old toolbar carried is one popover away, not gone.
    more = page.locator("#write-more .write-menu-body")
    for control in ("manuscript-link-edit", "manuscript-note-add-toolbar",
                    "manuscript-focus-toggle", "manuscript-sprint-toggle",
                    "manuscript-shortcuts-open", "manuscript-lens-menu",
                    "manuscript-figure"):
        assert more.locator(f"#{control}").count() == 1, control
    for name in ("heading1", "heading3", "paragraph", "numbered", "break",
                 "undo", "redo", "align-left", "pagebreak"):
        assert more.locator(f'[data-format="{name}"]').count() == 1, name


def test_the_book_leaves_the_chapter_column(page):
    book = page.locator("#write-book-menu .write-menu-body")
    for control in ("manuscript-import-writing", "manuscript-rename-book",
                    "manuscript-delete-book", "manuscript-read-toggle",
                    "manuscript-insights-toggle", "manuscript-outline-toggle",
                    "manuscript-export"):
        assert book.locator(f"#{control}").count() == 1, control
    rail = page.locator("#tab-manuscript .manuscript-rail")
    # With no book yet, starting one is the only thing left to do, so it
    # stays in the column rather than behind a menu.
    assert rail.locator("#manuscript-new-book").count() == 1
    assert page.locator("#manuscript-new-book").is_visible()
    assert rail.locator("#manuscript-book-select").count() == 1
    assert rail.locator("#manuscript-chapter-list").count() == 1
    assert rail.locator("#manuscript-new-chapter").count() == 1
    # The chapter list starts near the top of its column now.
    rail_box = _rect(page, "#tab-manuscript .manuscript-rail")
    list_box = _rect(page, "#manuscript-chapter-list")
    assert list_box["y"] - rail_box["y"] <= 210
    assert page.locator(".write-rail-emptied").count() >= 1


def test_the_panel_is_switched_in_one_place(page):
    # The four head buttons that duplicated the panel's own tabs are gone.
    for control in ("manuscript-plan-toggle", "manuscript-side-toggle",
                    "manuscript-search-toggle", "manuscript-style-toggle"):
        assert not page.locator(f"#{control}").is_visible(), control
    tabs = page.locator("#manuscript-side-tabs [data-side-tab]")
    assert tabs.count() == 6
    toggle = page.locator("#write-panel-toggle")
    assert toggle.inner_text() == "Chapter panel"
    assert toggle.get_attribute("aria-pressed") == "false"
    toggle.click()
    assert page.locator("#manuscript-side").is_visible()
    assert toggle.get_attribute("aria-pressed") == "true"
    # The panel's tabs still switch it, and the strip says where it points.
    page.locator('#manuscript-side-tabs [data-side-tab="insights"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert toggle.inner_text() == "Insights panel"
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


def test_both_menus_stay_on_screen_at_every_width(page):
    for width, height in ((1440, 900), (1280, 720), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
        for menu in ("write-more", "write-book-menu"):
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
