"""Geographic names on the World map: lettered at the fit apart from one
another, and the switch under Text and symbols hides and restores them."""
import json

import numpy as np
import pytest

pytestmark = pytest.mark.e2e

SHOWN = """() => {
  const layer = document.getElementById('map-name-layer');
  return Boolean(layer && !layer.classList.contains('hidden') && Number(layer.dataset.count) > 0);
}"""

HIDDEN = """() => {
  const layer = document.getElementById('map-name-layer');
  return !layer || layer.classList.contains('hidden');
}"""

# Each name drawn: its kind, text and box on screen.
NAMES = """() => Array.from(document.querySelectorAll('#map-name-layer g.map-name')).map(group => {
  const box = group.getBoundingClientRect();
  return {kind: group.dataset.kind, text: group.textContent,
          box: [box.left, box.top, box.right, box.bottom]};
})"""


def _overlap(a, b, slack=2.0):
    return not (a[2] - slack <= b[0] or b[2] - slack <= a[0]
                or a[3] - slack <= b[1] or b[3] - slack <= a[1])


def _name_the_fixture(world):
    """The browser fixture names no seas or lands: give it an ocean and its
    continents, as a generated world's summary holds them."""
    with np.load(world / "world_data.npz") as data:
        land = np.asarray(data["land"], dtype=bool)
    rows, cols = np.nonzero(~land)
    middle = len(rows) // 2
    path = world / "world_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["names"].update({
        "continents": {"L1": "Westmark", "L2": "Eastholm"},
        "ocean_sites": [{"row": int(rows[middle]), "col": int(cols[middle]),
                         "name": "The Long Sea", "shore_distance_km": 4000.0}],
    })
    path.write_text(json.dumps(summary), encoding="utf-8")


def test_the_world_map_letters_its_seas_and_lands_and_the_switch_hides_them(atlas_page):
    page = atlas_page.page
    _name_the_fixture(atlas_page.server.data_root / "worlds" / "world_professionalization")
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page.wait_for_function(SHOWN, timeout=60_000)
    names = page.evaluate(NAMES)
    assert names and all(name["text"].strip() for name in names)
    # The largest subjects are named first: oceans, seas and continents.
    big = [name for name in names if name["kind"] in ("ocean", "sea", "continent")]
    assert big
    for i, a in enumerate(big):
        for b in big[i + 1:]:
            assert not _overlap(a["box"], b["box"]), (a, b)
    page.evaluate("document.getElementById('map-names-toggle').click()")
    page.wait_for_function(HIDDEN)
    assert page.evaluate("localStorage.getItem('cartovox.mapNames')") == "off"
    page.evaluate("document.getElementById('map-names-toggle').click()")
    page.wait_for_function(SHOWN, timeout=60_000)
