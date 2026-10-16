"""A story pin's Players box, from the Sculptor's selected feature."""

import json
from pathlib import Path

import pytest

from test_sculpt_protection_flow import raise_sculptor


pytestmark = pytest.mark.e2e

PIN = "edit_story_watchtower"


def test_a_story_pins_players_box_saves_without_a_rebuild(atlas_page):
    page = atlas_page.page
    world = Path(atlas_page.server.world_dir)
    capital = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))["cradles"][0]
    (world / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": PIN, "name": "Old Watchtower", "lat": capital["lat"], "lon": capital["lon"],
         "kind": "Fortress"}]}), encoding="utf-8")
    atlas_page.open_fixture_world()

    raise_sculptor(page)
    page.wait_for_function(f"""() => (window.mapEditor.appliedEdits || [])
        .some(operation => operation.id === '{PIN}')""")
    page.get_by_label('Sculpt tool', exact=True).select_option('select')
    page.evaluate("([lat, lon]) => window.mapEditor.selectFeatureAt(lat, lon)",
                  [capital["lat"], capital["lon"]])
    target = f"story:story_pin:{PIN}"
    page.wait_for_function(f"""() => (window.mapEditor.featureCandidates || [])
        .some(feature => feature.id === '{target}')""")
    page.evaluate(f"() => window.mapEditor.chooseFeature('{target}')")
    box = page.locator('#feature-selection-players')
    box.wait_for(state='visible')
    # Unticked by default: the campaign's reveals decide.
    assert not box.is_checked()
    assert "show_players" not in json.loads((world / "overrides.json").read_text())["custom_pois"][0]

    box.check()
    page.wait_for_function(f"""() => window.mapEditor.appliedBaseline
        .find(operation => operation.id === '{PIN}')?.show_players === true
        && !window.mapEditor.storyPinPlayersPending""")
    assert json.loads((world / "overrides.json").read_text())["custom_pois"][0]["show_players"] is True
    # Saved at once, so nothing waits for Review & re-simulate.
    assert page.evaluate("() => window.mapEditor.appliedChangeCount()") == 0
    assert box.is_checked()

    box.uncheck()
    page.wait_for_function(f"""() => !('show_players' in window.mapEditor.appliedBaseline
        .find(operation => operation.id === '{PIN}'))
        && !window.mapEditor.storyPinPlayersPending""")
    assert "show_players" not in json.loads((world / "overrides.json").read_text())["custom_pois"][0]
