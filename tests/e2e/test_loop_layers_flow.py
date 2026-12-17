"""The added weather-loop layers open from the layer menu already on the panel."""
import hashlib

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

PHRASES = {
    "sea_temperature": "circulation anomaly",
    "cloud_cover": "Not a cloud-kind forecast",
    "overturning": "not a measured deep current",
    "humidity": "not a forecast",
    "snowpack": "does not change with the step",
}
REQUIRED = ("sea_temperature", "cloud_cover", "overturning")


def test_the_added_layers_open_beside_the_layers_already_there(atlas_page):
    from environment_atlas_helpers import _environment_fields

    world = atlas_page.server.world_dir
    _environment_fields(world)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    archive = world / "world_data.npz"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_world_tool("#btn-weather-year")
    select = page.locator("#weather-year-layer")
    expect(select).to_be_enabled()
    for layer in REQUIRED:
        expect(select.locator(f"option[value={layer}]")).to_have_count(1)
    legend = page.locator("#weather-year-legend")
    for layer, phrase in PHRASES.items():
        option = select.locator(f"option[value={layer}]")
        if option.count() == 0:
            continue
        select.select_option(layer)
        expect(legend).to_contain_text(phrase)
        assert legend.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == digest
