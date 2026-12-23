"""Nothing on the World map starts behind its top bar.

At 960 px the World map's task rail wraps to two rows. Every drawer, card and
bar placed at the top of the map starts at one shared line,
``--world-drawer-top`` (web/world-workspace.css), which follows the rail's
measured height. This reveals each of them in turn, in six languages at 125%
text, and finds any whose own top puts it behind the bar.
"""
import pytest

pytestmark = pytest.mark.e2e

#: Not cards of the map: the map's own marker, the retired head (its controls
#: moved to the rail), and Render Studio's full-height picture, which stands
#: in front of the whole workspace.
APART = ["keyboard-map-cursor", "map-head", "render-preview-stage"]

#: Made by a script only once in use: added here as those scripts add them.
MADE = """
<div id="trade-bar"><output>1</output></div>
<div class="region-draw-layer"><p class="region-draw-hint">1</p></div>
<div class="map-town-era">1</div>
<div class="map-grid-card">1</div>
<div class="map-grid-card true-size-card">1</div>
<div class="map-export-grid">1</div>
<div class="map-tile-progress">1</div>
"""

BEHIND = """([apart, made]) => {
  const rail = document.getElementById('world-task-rail');
  const bar = rail.getBoundingClientRect();
  const viewport = document.getElementById('map-viewport');
  const probes = document.createElement('template');
  probes.innerHTML = made;
  const added = [...probes.content.children];
  viewport.append(...added);
  const behind = [];
  const checked = [];
  const name = node => node.id || String(node.className);
  const look = parent => {
    for (const node of [...parent.children]) {
      if (node === rail || rail.contains(node) || node instanceof SVGElement
          || ['SCRIPT', 'STYLE', 'TEMPLATE', 'CANVAS', 'IMG'].includes(node.tagName)) continue;
      if (node.contains(rail)) { look(node); continue; }
      if (apart.some(word => node.id === word || node.classList.contains(word))) continue;
      const was = [node.hidden, node.className, node.getAttribute('style')];
      node.hidden = false;
      node.classList.remove('hidden');
      if (getComputedStyle(node).display === 'none') node.style.setProperty('display', 'block', 'important');
      const box = node.getBoundingClientRect();
      const placed = ['absolute', 'fixed'].includes(getComputedStyle(node).position);
      const wholeMap = box.width >= innerWidth * .6 && box.height >= innerHeight * .5;
      if (placed && !wholeMap) {
        checked.push(name(node));
        if (box.left < bar.right - 1 && box.right > bar.left + 1
            && box.top < bar.bottom - 1 && box.bottom > bar.top + 1) {
          behind.push([name(node), Math.round(box.top), Math.round(bar.bottom)]);
        }
      } else if (!node.matches('#map-stage, .map-sharp-group')) look(node);
      node.hidden = was[0];
      node.className = was[1];
      if (was[2] === null) node.removeAttribute('style'); else node.setAttribute('style', was[2]);
    }
  };
  look(document.getElementById('tab-studio'));
  added.forEach(node => node.remove());
  return { rows: Math.round(bar.height / 38), behind, checked };
}"""


@pytest.mark.viewports("minimum", reason="the bar wraps to two rows at the smallest window")
def test_nothing_on_the_map_starts_behind_a_top_bar_of_two_rows(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    wrong = {}
    for language in ("en", "de", "fr", "es", "pt", "pl"):
        page.evaluate("language => atlasAppSettings.set({appearance: {language, textScale: 1.25}})", language)
        atlas_page.reload()
        atlas_page.open_fixture_world()
        page.wait_for_function("document.getElementById('world-task-rail').getBoundingClientRect().height > 60")
        found = page.evaluate(BEHIND, [APART, MADE])
        assert found["rows"] == 2, (language, found["rows"])
        assert {"map-editor-feedback", "flat-world-card", "trade-bar", "map-town-era"} <= set(found["checked"])
        if found["behind"]:
            wrong[language] = found["behind"]
    assert not wrong, wrong
    # A drawer opened for real, and a Sculptor message, start under both rows.
    page.evaluate("window.mapEditor.flashFeedback('Moved 2 265 km')")
    page.locator("#btn-place-finder").click()
    page.wait_for_function("""() => {
      const foot = document.getElementById('world-task-rail').getBoundingClientRect().bottom;
      const box = document.getElementById('map-editor-feedback').getBoundingClientRect();
      return box.height > 0 && box.top >= foot;
    }""")
