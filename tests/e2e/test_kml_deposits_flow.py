"""The existing export menu downloads KML with the model's same deposit points."""
from tests.e2e.map_shell import open_world_export_formats
import hashlib
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from playwright.sync_api import expect

from world.deposits import world_deposits

pytestmark = pytest.mark.e2e
NS = {"k": "http://www.opengis.net/kml/2.2"}


def test_kml_menu_download_preserves_current_deposit_points(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    world = atlas_page.server.data_root / "worlds/world_professionalization"
    records = world_deposits(str(world), write_cache=False)["deposits"]
    assert records and {row["status"] for row in records} <= {"worked", "undiscovered"}
    tracked = [world / name for name in ("world_data.npz", "world_config.json", "world_summary.json", "world_lore.json")]
    before = {str(path.name): hashlib.sha256(path.read_bytes()).hexdigest() for path in tracked}
    open_world_export_formats(page)
    control = page.locator("#btn-dl-kml")
    expect(control).to_be_visible()
    expect(control).to_contain_text("Places, roads and deposits")
    control.scroll_into_view_if_needed()
    bounds = control.bounding_box()
    assert bounds and bounds["x"] >= 0 and bounds["y"] >= 0
    assert bounds["x"] + bounds["width"] <= atlas_page.viewport["width"] + 1
    assert bounds["y"] + bounds["height"] <= atlas_page.viewport["height"] + 1
    assert control.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    captures = Path(os.environ.get("CARTOVOX_KML_CAPTURES", str(tmp_path)))
    captures.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(captures / f"kml-menu-{atlas_page.viewport['name']}.png"), full_page=True)
    with page.expect_download(timeout=15000) as pending:
        control.click()
    target = captures / f"deposits-{atlas_page.viewport['name']}.kml"
    pending.value.save_as(target)
    # Exported files are named after the world, not its folder (efdb28fd).
    assert pending.value.suggested_filename == "meridian-test-world_places.kml"
    root = ET.fromstring(target.read_bytes())
    marks = []
    for folder in root.findall("k:Document/k:Folder", NS):
        if folder.find("k:name", NS).text == "Deposits":
            marks = folder.findall("k:Folder/k:Placemark", NS)
    actual = {}
    for mark in marks:
        data = {row.get("name"): row.find("k:value", NS).text
                for row in mark.findall("k:ExtendedData/k:Data", NS)}
        actual[data["cartovox_id"]] = (data, [float(value) for value in mark.find("k:Point/k:coordinates", NS).text.split(",")])
    assert set(actual) == {row["id"] for row in records}
    for row in records:
        data, coordinates = actual[row["id"]]
        assert coordinates[:2] == pytest.approx([row["lon"], row["lat"]], abs=1e-8)
        assert data["mineral"] == row["mineral"] and data["status"] == row["status"]
        assert data["provenance"] == "modelled potential"
    after = {str(path.name): hashlib.sha256(path.read_bytes()).hexdigest() for path in tracked}
    assert before == after
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    (captures / f"kml-{atlas_page.viewport['name']}-receipt.json").write_text(json.dumps({
        "viewport": atlas_page.viewport, "deposits": len(records),
        "statuses": sorted({row["status"] for row in records}), "source_hashes_before": before,
        "source_hashes_after": after, "download_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "identities": sorted(actual), "scope": "Existing model on a disposable saved fixture, not native GIS qualification."}, indent=2) + "\n")
