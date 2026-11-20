"""The extracted archive is a real file:// app, even with the browser offline."""
from pathlib import Path
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from professionalization_world import build_professionalization_world
from world import offline_web_map

pytestmark = pytest.mark.e2e


def test_extracted_web_map_uses_only_its_own_folder(tmp_path, browser_engine, monkeypatch):
    monkeypatch.setattr(offline_web_map, "MAX_LEVEL", 1)
    world = build_professionalization_world(tmp_path / "worlds")
    archive_path = Path(offline_web_map.build(str(world)))
    folder = tmp_path / "export"
    try:
        with ZipFile(archive_path) as archive:
            archive.extractall(folder)
    finally:
        archive_path.unlink()
    with browser_engine.new_context(offline=True, viewport={"width": 1440, "height": 1000}) as context:
        page = context.new_page()
        requests, errors = [], []
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((folder / "index.html").as_uri())
        page.wait_for_function("() => document.querySelector('#tiles img')?.naturalWidth > 0")
        page.locator("#search").fill("Westhaven")
        page.locator("#places button").filter(has_text="Westhaven").first.click()
        expect(page.locator("#place")).to_be_visible()
        page.locator("#zoom-in").click()
        page.locator("#layer").select_option("biomes")
        page.wait_for_function("""() => [...document.querySelectorAll('#tiles img')]
            .every(img => img.complete && img.naturalWidth && img.src.includes('/biomes/'))""")
        assert not errors
        assert requests and all(url.startswith(folder.as_uri() + "/") for url in requests)
