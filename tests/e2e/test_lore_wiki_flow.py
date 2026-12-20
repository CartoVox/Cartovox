"""The lore and pins wiki (FK-11): the Chronicle's Lore wiki button.

After a century of Living History, Lore wiki downloads a zip of linked
Markdown pages (an index, the era, every realm, the history pins), every link
reaching a page; a German reader gets German folders and headings; the
button sits in the window with nothing cut off at desktop and 960x640; and
the world's saved files are untouched by the download.
"""
import hashlib
import io
import re
import zipfile

import pytest
from playwright.sync_api import expect

from test_living_history_flow import WORLD_ID, _open_chronicle, _wait_for_the_run, history_page  # noqa: F401
from tests.e2e.test_continent_map_flow import _nothing_clipped

pytestmark = pytest.mark.e2e

LINK = re.compile(r"\[\[([^\]|#]+)(?:#\^([a-z0-9-]+))?\|[^\]]*\]\]")


def _download(page):
    with page.expect_download(timeout=60_000) as caught:
        page.locator("#chronicle-lore-wiki").click()
    download = caught.value
    body = open(download.path(), "rb").read()
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        return download.suggested_filename, {n: archive.read(n).decode("utf-8") for n in archive.namelist()}


@pytest.mark.viewports('desktop', 'minimum', reason='the Chronicle head and its button must fit at 960x640')
def test_the_lore_wiki_downloads_linked_pages_in_the_readers_language(history_page, viewport):
    page = _open_chronicle(history_page)
    world = history_page.server.data_root / "worlds" / WORLD_ID
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#chronicle-history-run").click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)

    def hashes():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir() if p.is_file()}

    before = hashes()
    button = page.locator("#chronicle-lore-wiki")
    button.scroll_into_view_if_needed()
    expect(button).to_be_visible()
    expect(button).to_have_text("Lore wiki")
    box = button.bounding_box()
    width = page.viewport_size["width"]
    assert box["x"] >= 0 and box["x"] + box["width"] <= width, (box, viewport)
    _nothing_clipped(page, ".chronicle-head-exports")

    name, pages = _download(page)
    assert name.endswith(".zip") and "lore" in name
    assert "Index.md" in pages
    assert any(path.startswith("Eras/") for path in pages)
    realms = [path for path in pages if path.startswith("Realms/")]
    assert len(realms) >= 5, sorted(pages)
    assert "Pins/History pins.md" in pages
    links = 0
    for path, text in pages.items():
        assert text.startswith("---\n"), path
        for target, block in LINK.findall(text):
            links += 1
            assert f"{target}.md" in pages, (path, target)
            if block:
                assert f"^{block}" in pages[f"{target}.md"], (path, target, block)
    assert links > 20
    assert any("#^ev-" in pages[path] for path in realms)

    # In German: German folders and headings, the same pages.
    page.evaluate("() => window.atlasAppSettings.set({appearance: {language: 'de'}})")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    expect(button).to_have_text("Lore-Wiki")
    _nothing_clipped(page, ".chronicle-head-exports")
    _name, german = _download(page)
    assert len(german) == len(pages)
    assert any(path.startswith("Epochen/") for path in german)
    assert any(path.startswith("Reiche/") for path in german)
    assert "## Epochen" in german["Register.md"]
    page.evaluate("() => window.atlasAppSettings.set({appearance: {language: 'en'}})")

    # The download wrote nothing to the world.
    assert hashes() == before
