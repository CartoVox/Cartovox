"""Recorded rebuild releases surface as advisory prose checks, across layouts."""
from urllib.parse import quote
from pathlib import Path
import os

import pytest
from playwright.sync_api import expect

from test_manuscript_split_flow import _book
from world import name_continuity as nc

pytestmark = pytest.mark.e2e
BASE = "/api/worlds/world_professionalization"


def test_removed_place_prose_finding_is_advisory_and_preserves_text(atlas_page, tmp_path):
    page = atlas_page.page
    book = f"Released place {atlas_page.viewport['name']}"
    chapter, _ = _book(atlas_page, book)
    root = atlas_page.server.data_root / "worlds" / "world_professionalization"
    # Use the actual post-rebuild review writer with a recorded old identity.
    nc.write_released(str(root), {"released_names": [{"bucket": "cities", "feature_id": "t999",
        "name": "Lostford", "released_by": "rebuild"}], "released_entries": []}, {})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page.locator("#manuscript-book-select").select_option(book)
    editor = page.locator("#manuscript-editor-pane .manuscript-prose")
    expect(editor).to_contain_text("The lantern swung.")
    text = "At dusk they reached Lostford. The lantern swung."
    editor.fill(text)
    page.locator("#manuscript-save").click()
    expect(page.locator("#manuscript-status")).to_have_text("Saved")
    chapter_url = f"{atlas_page.server.url}{BASE}/manuscript/chapter?book={quote(book)}&chapter={quote(chapter)}"
    saved = page.request.get(chapter_url).json()
    page.locator('#manuscript-side-tabs [data-side-tab="insights"]').click()
    page.locator("#manuscript-checks-run").click()
    finding = page.locator(".ms-check-removed-place")
    expect(finding).to_have_count(1)
    expect(finding.locator(".ms-check-type")).to_have_text("Removed place")
    expect(finding.locator(".ms-check-excerpt")).to_have_text("At dusk they reached Lostford.")
    expect(finding.locator(".ms-check-excerpt strong")).to_have_text("Lostford")
    expect(finding.locator(".ms-check-message")).to_contain_text("saved rebuild review released")
    finding.scroll_into_view_if_needed()
    assert page.locator("#manuscript-side").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    capture_dir = Path(os.environ.get("CARTOVOX_REMOVED_PLACE_CAPTURES", str(tmp_path)))
    capture_dir.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(capture_dir / f"removed-place-{atlas_page.viewport['name']}.png"), full_page=True)
    finding.locator("[data-check-accept]").click()
    expect(finding).to_have_count(0)
    kept = page.locator("details").filter(has=page.locator("[data-check-restore]"))
    kept.locator("summary").click()
    kept.locator("[data-check-restore]").click()
    expect(finding).to_have_count(1)
    # The author's log settles the advisory; it does not change story prose.
    (root / "codex" / "Continuity_Log.md").write_text("Lostford still stands in this book after the rebuild.\n", encoding="utf-8")
    page.locator("#manuscript-checks-run").click()
    expect(finding).to_have_count(0)
    settled = page.locator("details").filter(has=page.locator(".ms-check-settled"))
    expect(settled.locator("summary")).to_contain_text("settled by your log")
    settled.locator("summary").click()
    expect(settled).to_contain_text("Lostford still stands in this book")
    assert page.request.get(chapter_url).json() == saved
    expect(editor).to_contain_text(text)
