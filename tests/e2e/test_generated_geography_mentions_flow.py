"""A real accepted named-geography comparison reaches the author in three layouts."""
import hashlib
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.test_generated_geography_rebuild_history import geography
from tests import test_rebuild_drafts as fixtures
from world import rebuild_drafts as drafts
from world.manifest import load_manifest
from world.manuscript import create_book, create_chapter
from world.manuscript.links import continuity_report
from world.rebuild_place_history import read_history

pytestmark = pytest.mark.e2e


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('settlement_coverage', ['complete', 'unavailable'])
def test_accepted_geography_mentions_are_reachable_and_advisory(atlas_page, monkeypatch, tmp_path, settlement_coverage):
    page = atlas_page.page
    repository = Path(__file__).resolve().parents[2]
    execution_sources = {path: sha(repository / path) for path in (
        'world/rebuild_geography_history.py', 'world/rebuild_place_history.py',
        'world/rebuild_drafts.py', 'world/manuscript/removed_places.py',
        'tests/test_generated_geography_rebuild_history.py',
        'tests/test_generated_settlement_rebuild_history.py',
        'tests/e2e/test_generated_geography_mentions_flow.py')}
    source = atlas_page.server.world_dir
    book = 'Geography after rebuild'
    text = 'They crossed Silverthread at dawn. They reached Ambermere by night. Stillwater rested.'
    geography(source, {'rivers': [('R1', 'Silverthread', 0, 0)],
                       'lakes': [('K1', 'Ambermere', -20, -20), ('K2', 'Stillwater', 20, 20)]})
    create_book(str(source), book)
    create_chapter(str(source), book, 'Arrival', markdown=text)
    author = source / 'codex/novels' / book / 'Arrival.md'
    metadata = author.parent / 'manuscript.json'
    author_before, metadata_before = author.read_bytes(), metadata.read_bytes()
    original_summary = sha(source / 'world_summary.json')
    original_numeric = sha(source / 'world_data.npz')
    submission = fixtures.submission()
    submission['active_revision'] = load_manifest(str(source))['active_revision']
    monkeypatch.setattr(fixtures, 'submission', lambda: submission)
    # Build and accept via the real draft adapters; the expensive physical
    # producer is the established isolated fixture simulator, not a user world.
    identifiers = ({'desktop': 'c', 'laptop': 'd', 'minimum': '0', 'compact': 'e'} if settlement_coverage == 'complete'
                   else {'desktop': 'a', 'laptop': 'b', 'minimum': '9', 'compact': 'f'})
    identifier = identifiers[atlas_page.viewport['name']] * 32
    folder, state = fixtures.ready(source, monkeypatch, identifier=identifier)
    geography(folder / 'world', {'rivers': [('R1', 'Another River', 60, 60)],
                                'lakes': [('K1', 'Another Lake', -60, -60), ('K9', 'New Stillwater Name', 20, 20)]})
    if settlement_coverage == 'unavailable':
        baseline = folder / 'before' / 'world_summary.json'
        data = json.loads(baseline.read_text()); data.pop('towns', None); baseline.write_text(json.dumps(data))
    state = drafts._read(folder); state['report'] = drafts.compare(folder / 'before', folder / 'world')
    drafts._write(folder, state)
    expected_numeric = sha(folder / 'world' / 'world_data.npz')
    drafts.act(source, state['id'], 'adopt')
    kept = folder / 'replaced'
    assert sha(kept / 'world_summary.json') == original_summary
    assert sha(kept / 'world_data.npz') == original_numeric
    assert (kept / 'codex/novels' / book / 'Arrival.md').read_bytes() == author_before
    assert author.read_bytes() == author_before
    assert metadata.read_bytes() == metadata_before
    assert sha(source / 'world_data.npz') == expected_numeric
    report = continuity_report(str(source), book)
    expected_quotes = sorted(row['quote'] for chapter in report['chapters']
                             for row in chapter['scene_issues'] if row['kind'] == 'removed-place')
    assert expected_quotes == ['Ambermere', 'Silverthread']
    coverage = next(row for row in report['coverage']['checks'] if row['id'] == 'removed_places')
    if settlement_coverage == 'unavailable':
        assert read_history(source)['events'][0]['status'] == 'unavailable'
        assert 'Settlement comparison coverage is unavailable' in coverage['reason']
    page.locator('#archive-grid .card-media-open[data-world-id="world_professionalization"]').click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    expect(page.locator('#world-dashboard .eyebrow[data-active-revision="r0002"]')).to_be_attached()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    editor = page.locator('#manuscript-editor-pane .manuscript-prose')
    expect(editor).to_contain_text(text)
    side = page.locator('#manuscript-side')
    if side.evaluate("el => el.classList.contains('hidden')"):
        page.locator('#write-panel-toggle').click()
    page.locator('#manuscript-side-tabs [data-side-tab="insights"]').click()
    page.locator('#manuscript-checks-run').click()
    findings = page.locator('.ms-check-removed-place')
    expect(findings).to_have_count(2)
    assert sorted(findings.locator('.ms-check-excerpt strong').all_text_contents()) == expected_quotes
    expect(findings.first.locator('.ms-check-message')).to_contain_text('no carried correspondence')
    findings.first.scroll_into_view_if_needed()
    assert side.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    captures = Path(os.environ.get('CARTOVOX_GEOGRAPHY_CAPTURES', str(tmp_path)))
    captures.mkdir(parents=True, exist_ok=True)
    capture_name = ('geography-mentions-' + ('partial-' if settlement_coverage == 'unavailable' else '')
                    + atlas_page.viewport['name'])
    page.screenshot(path=str(captures / (capture_name + '.png')), full_page=True)
    if settlement_coverage == 'unavailable':
        details = page.locator('#manuscript-side details').filter(has=page.get_by_text('Check coverage', exact=True))
        details.locator('summary').click()
        expect(details).to_contain_text('Settlement comparison coverage is unavailable')
        details.locator('.manuscript-checks-item').filter(
            has_text='Settlement comparison coverage is unavailable').evaluate(
                "node => node.scrollIntoView({block: 'end'})")
        page.screenshot(path=str(captures / f'geography-mentions-partial-coverage-{atlas_page.viewport["name"]}.png'), full_page=True)
    findings.first.locator('[data-check-accept]').click()
    expect(findings).to_have_count(1)
    accepted = page.locator('details').filter(has=page.locator('[data-check-restore]'))
    accepted.locator('summary').click()
    accepted.locator('[data-check-restore]').click()
    expect(findings).to_have_count(2)
    assert author.read_bytes() == author_before
    assert sha(source / 'world_data.npz') == expected_numeric
    assert sha(kept / 'world_data.npz') == original_numeric
    evidence = dict(viewport=atlas_page.viewport, quotes=expected_quotes,
        original_summary_sha256=original_summary, original_numeric_sha256=original_numeric,
        accepted_numeric_sha256=expected_numeric, author_sha256=sha(author),
        author_bytes_preserved=True, metadata_bytes_preserved=True,
        actual_accepted_comparison=True, no_horizontal_overflow=True,
        accepted_history_event=read_history(source)['events'][0],
        coverage=coverage, settlement_coverage=settlement_coverage, execution_sources=execution_sources)
    (captures / (capture_name + '.json')).write_text(json.dumps(evidence, indent=2) + '\n')
