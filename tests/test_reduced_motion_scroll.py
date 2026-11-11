"""Reduced motion reaches scripted scrolling too.

The stylesheet's reduced-motion rule stops CSS animations and smooth
scrolling, but a script's own scrollIntoView({behavior: 'smooth'}) is not
CSS: with motion reduced it must jump to where it was going.
"""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"

PAGE = """<!doctype html><html><body>
<div id="box" style="height:200px;overflow:auto"><div style="height:3000px"></div>
<p id="far">far</p></div></body></html>"""


def _scrolled(page, motion):
    return page.evaluate("""motion => {
      document.documentElement.setAttribute('data-motion', motion);
      const box = document.getElementById('box');
      box.scrollTop = 0;
      document.getElementById('far').scrollIntoView({behavior: 'smooth'});
      const element = box.scrollTop;
      box.scrollTop = 0;
      box.scrollTo({top: 1500, behavior: 'smooth'});
      return [element, box.scrollTop];
    }""", motion)


def test_a_smooth_scroll_jumps_when_motion_is_reduced(playwright_browser):
    page = playwright_browser.new_page()
    try:
        page.set_content(PAGE)
        page.add_script_tag(content=(WEB / "app-settings.js").read_text(encoding="utf-8"))
        page.evaluate("() => AtlasAppSettings.install(window)")
        page.evaluate("() => AtlasAppSettings.install(window)")  # wrapped once, not twice
        assert page.evaluate("Element.prototype.scrollIntoView.cartovoxCalm") is True
        reduced = _scrolled(page, "reduced")
        assert reduced[0] > 2000 and reduced[1] == 1500
    finally:
        page.close()
