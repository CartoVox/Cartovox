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
    expect(page.locator("#manuscript-status")).to_have_text("Saved with this book")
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


def test_accepted_natural_region_report_journey(atlas_page, tmp_path, monkeypatch):
    """A real accepted/adopted draft feeds the author-facing report unchanged."""
    import hashlib
    import json
    from tests.test_generated_region_rebuild_history import save_regions
    from tests.test_rebuild_drafts import Handle
    from world import rebuild_drafts as drafts
    from world.manifest import load_manifest
    from world.rebuild_place_history import FILE, read_history

    page = atlas_page.page
    book = f"Natural region {atlas_page.viewport['name']}"
    chapter, _ = _book(atlas_page, book)
    root = atlas_page.server.data_root / 'worlds' / 'world_professionalization'
    save_regions(root, [('Amberplain', list(range(6))), ('Stillvale', list(range(20, 28)))])
    submission = dict(active_revision=load_manifest(str(root))['active_revision'], override_strategy='append',
        overrides={'elevation_nudges': [dict(id='edit_region_probe', mode='delta', lat=0, lon=0, radius_km=100, delta_m=10)]})
    identifier = hashlib.sha256(book.encode()).hexdigest()[:32]
    folder, state, _ = drafts.reserve(root, submission, identifier)
    def simulate(_world_id, _seed, _preset, _overrides, **kwargs):
        save_regions(Path(kwargs['output_dir']), [('Replacement', list(range(100, 106))), ('New Vale Name', list(range(20, 28)))])
    monkeypatch.setattr('world.override.resimulate_with_overrides', simulate)
    handle = Handle(); drafts.run(handle, root, identifier)
    assert handle.done and not handle.error
    numeric = (folder / 'world' / 'world_data.npz').read_bytes()
    sidecar = (folder / 'world' / 'physiography.json').read_bytes()
    drafts.act(root, identifier, 'adopt')
    assert (root / 'world_data.npz').read_bytes() == numeric
    assert (root / 'physiography.json').read_bytes() == sidecar
    event = read_history(root)['events'][-1]['geography']['natural_regions']
    assert event['status'] == 'recorded' and event['unpaired'] == ['phys_0000']
    page.locator('#archive-grid .card-media-open[data-world-id="world_professionalization"]').click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    revision = load_manifest(str(root))['active_revision']
    page.locator('#world-dashboard .eyebrow').filter(has_text=f'Active {revision}').wait_for(state='attached')
    atlas_page.wait_for_map_ready()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    editor = page.locator('#manuscript-editor-pane .manuscript-prose')
    expect(editor).to_contain_text('The lantern swung.')
    text = 'They crossed Amberplain. Stillvale slept.'
    editor.fill(text)
    page.locator('#manuscript-save').click()
    expect(page.locator('#manuscript-status')).to_have_text('Saved with this book')
    chapter_url = f"{atlas_page.server.url}{BASE}/manuscript/chapter?book={quote(book)}&chapter={quote(chapter)}"
    saved = page.request.get(chapter_url).json()
    protected = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ('world_data.npz', 'physiography.json', FILE, f'codex/novels/{book}/{chapter}.md')}
    page.locator('#manuscript-side-tabs [data-side-tab="insights"]').click()
    page.locator('#manuscript-checks-run').click()
    finding = page.locator('.ms-check-removed-place')
    expect(finding).to_have_count(1)
    expect(finding.locator('.ms-check-excerpt strong')).to_have_text('Amberplain')
    expect(finding.locator('.ms-check-message')).to_contain_text('no carried correspondence')
    expect(page.locator('#manuscript-side')).to_contain_text('Natural-region evidence is present in 1 of 1')
    finding.scroll_into_view_if_needed()
    assert page.locator('#manuscript-side').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    capture_dir = Path(os.environ.get('CARTOVOX_REGION_MENTION_CAPTURES', str(tmp_path)))
    capture_dir.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(capture_dir / f'natural-region-{atlas_page.viewport["name"]}.png'), full_page=True)
    finding.locator('[data-check-accept]').click()
    expect(finding).to_have_count(0)
    kept = page.locator('details').filter(has=page.locator('[data-check-restore]'))
    kept.locator('summary').click()
    kept.locator('[data-check-restore]').click()
    expect(finding).to_have_count(1)
    assert page.request.get(chapter_url).json() == saved
    assert protected == {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}
    # Ordinary saved name reuse makes the old label ambiguous and invalidates
    # report freshness; rerunning the author's report suppresses the advisory.
    data = json.loads((root / 'physiography.json').read_text())
    data['regions'][0]['name'] = 'Amberplain'
    (root / 'physiography.json').write_text(json.dumps(data))
    page.locator('#manuscript-checks-run').click()
    expect(finding).to_have_count(0)
    assert page.request.get(chapter_url).json() == saved
    (capture_dir / f'natural-region-{atlas_page.viewport["name"]}.json').write_text(json.dumps(dict(
        viewport=atlas_page.viewport, accepted_draft=identifier, region_evidence=event,
        before_after_protected_hashes=protected, report_count_before_name_reuse=1,
        report_count_after_name_reuse=0, chapter_unchanged=True), indent=2) + '\n')
