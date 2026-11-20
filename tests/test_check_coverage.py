"""Negative coverage cases: absence of findings is not proof that checks ran."""
import json
from pathlib import Path

import pytest

from test_gazetteer import build_world
from world import gazetteer
from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.check_coverage import input_fingerprint
from world.manuscript.links import continuity_report
from studio_routes.world_manuscript_reads import get_manuscript_continuity


@pytest.fixture
def book(tmp_path):
    root = build_world(tmp_path)
    create_book(str(root), 'Coverage')
    create_chapter(str(root), 'Coverage', 'Opening', markdown='Word came from Stilmere. [[No such page]]\n')
    return root


def families(report):
    return {row['id']: row for row in report['coverage']['checks']}


def test_index_failure_defers_world_link_findings_and_reports_partial_coverage(book, monkeypatch):
    healthy = continuity_report(str(book), 'Coverage')
    assert healthy['totals']['scene_issues'] == 1
    assert healthy['coverage']['complete'] is True
    original = gazetteer.build_gazetteer_index
    def fail(_root, *, write_cache):
        assert write_cache is False
        raise OSError('Unavailable index')
    monkeypatch.setattr(gazetteer, 'build_gazetteer_index', fail)
    report = continuity_report(str(book), 'Coverage')
    assert report['totals']['scene_issues'] == 0
    # A bare link can resolve to a physical feature with no Markdown page.
    # Without the index, calling it broken would be a false finding.
    assert report['totals']['unresolved_links'] == 0
    assert families(report)['references']['status'] == 'unavailable'
    assert families(report)['spelling']['status'] == 'unavailable'
    assert report['coverage']['complete'] is False
    assert report['chapters'][0]['complete'] is False
    monkeypatch.setattr(gazetteer, 'build_gazetteer_index', original)
    assert continuity_report(str(book), 'Coverage')['coverage']['complete'] is True


def test_no_located_scenes_are_not_applicable_not_a_world_read_failure(book):
    report = continuity_report(str(book), 'Coverage')
    assert families(report)['travel']['status'] == 'not_applicable'
    assert families(report)['travel']['eligible'] == 0
    assert 'No eligible' in families(report)['travel']['reason']


@pytest.mark.parametrize('damage', ['missing', 'corrupt', 'missing-season'])
def test_missing_or_corrupt_arrays_do_not_look_like_clear_climate(book, damage):
    update_manuscript(str(book), {'action': 'set_scene', 'book': 'Coverage', 'chapter': 'Opening',
                                  'scene': 'open', 'details': {'location_id': 'cities:C1', 'day': 150}})
    data = book / 'world_data.npz'
    if damage == 'missing':
        data.unlink()
    elif damage == 'corrupt':
        data.write_bytes(b'not an archive')
    else:
        import numpy as np
        with np.load(data, allow_pickle=False) as archive:
            fields = {key: archive[key] for key in archive.files if key != 'season_midsummer_temperature'}
        np.savez_compressed(data, **fields)
    report = continuity_report(str(book), 'Coverage')
    assert report['coverage']['complete'] is False
    assert families(report)['climate']['status'] == 'unavailable'
    assert report['totals']['unresolved_links'] == 1


def test_missing_chapter_is_unreadable_not_zero_words_or_clear(book):
    (book / 'codex' / 'novels' / 'Coverage' / 'Opening.md').unlink()
    report = continuity_report(str(book), 'Coverage')
    assert report['chapters'][0]['words'] is None
    assert report['chapters'][0]['complete'] is False
    assert families(report)['text']['status'] == 'unavailable'
    assert families(report)['references']['status'] == 'unavailable'


def test_unreadable_log_keeps_findings_and_reports_unavailable_canon(book, monkeypatch):
    from world.manuscript import canon
    original = canon._log_statements
    def fail(_root, **kwargs):
        raise PermissionError('log unavailable')
    monkeypatch.setattr(canon, '_log_statements', fail)
    report = continuity_report(str(book), 'Coverage')
    assert report['totals']['scene_issues'] == 1
    assert families(report)['canon']['status'] == 'unavailable'
    monkeypatch.setattr(canon, '_log_statements', original)
    assert continuity_report(str(book), 'Coverage')['coverage']['complete'] is True


@pytest.mark.parametrize('name', ['lore_overrides.json', 'name_registry.json', 'historical_map.json'])
def test_damaged_optional_author_files_are_not_silently_empty(book, name):
    (book / name).write_text('{damaged', encoding='utf-8')
    update_manuscript(str(book), {'action': 'set_scene', 'book': 'Coverage', 'chapter': 'Opening',
                                  'scene': 'open', 'details': {'year': 400}})
    report = continuity_report(str(book), 'Coverage')
    assert report['coverage']['complete'] is False
    key = {'lore_overrides.json': 'canon', 'name_registry.json': 'renames', 'historical_map.json': 'history'}[name]
    assert families(report)[key]['status'] == 'unavailable'


def test_failed_family_does_not_discard_other_healthy_prose_checks(book, monkeypatch):
    from world.manuscript import prose_claims
    def fail(*args):
        raise RuntimeError('check implementation failure')
    monkeypatch.setattr(prose_claims, 'distance_claim_issues', fail)
    report = continuity_report(str(book), 'Coverage')
    assert report['totals']['scene_issues'] == 1
    assert families(report)['distance']['status'] == 'failed'
    assert families(report)['spelling']['status'] == 'checked'


def test_freshness_tracks_chapter_canon_and_world_but_not_display_cache(book):
    fingerprint = input_fingerprint(str(book), 'Coverage')
    (book / 'display-cache').mkdir()
    (book / 'display-cache' / 'map.png').write_bytes(b'drawing')
    assert input_fingerprint(str(book), 'Coverage') == fingerprint
    page = book / 'codex' / 'novels' / 'Coverage' / 'Opening.md'
    page.write_text('Changed prose.\n', encoding='utf-8')
    changed = input_fingerprint(str(book), 'Coverage')
    assert changed != fingerprint
    (book / 'codex' / 'Continuity_Log.md').write_text('Highport is a village.\n', encoding='utf-8')
    canon = input_fingerprint(str(book), 'Coverage')
    assert canon != changed
    config = json.loads((book / 'world_config.json').read_text())
    config['radius_km'] = 7000
    (book / 'world_config.json').write_text(json.dumps(config))
    assert input_fingerprint(str(book), 'Coverage') != canon


def test_freshness_works_through_symlinked_worlds(book, tmp_path):
    link = tmp_path / 'world-link'
    link.symlink_to(book, target_is_directory=True)
    assert input_fingerprint(str(link), 'Coverage') == input_fingerprint(str(book), 'Coverage')


def test_another_books_prose_does_not_stale_this_report(book):
    create_book(str(book), 'Other')
    create_chapter(str(book), 'Other', 'Other opening', markdown='Another book.\n')
    before = input_fingerprint(str(book), 'Coverage')
    page = book / 'codex/novels/Other/Other opening.md'
    page.write_text('Only the other book changed.\n')
    assert input_fingerprint(str(book), 'Coverage') == before
    # A different link target name still affects this report.
    page.rename(page.with_name('Renamed opening.md'))
    assert input_fingerprint(str(book), 'Coverage') != before


def test_freshness_route_checks_saved_inputs_without_rerunning_checks(book, monkeypatch):
    fingerprint = input_fingerprint(str(book), 'Coverage')
    def must_not_run(*args):
        raise AssertionError('freshness must not run checks')
    import world.manuscript
    monkeypatch.setattr(world.manuscript, 'continuity_report', must_not_run)
    result = get_manuscript_continuity(book.name, str(book), {'book': ['Coverage'], 'fingerprint': [fingerprint]}, {})
    assert result.body['fresh'] is True
    (book / 'codex' / 'Continuity_Log.md').write_text('New canon.\n')
    result = get_manuscript_continuity(book.name, str(book), {'book': ['Coverage'], 'fingerprint': [fingerprint]}, {})
    assert result.body['fresh'] is False


def test_changes_during_checking_are_reported_out_of_date(book, monkeypatch):
    from world.manuscript import prose_claims
    original = prose_claims.renamed_issues
    def change(*args):
        (book / 'codex' / 'Continuity_Log.md').write_text('New canon during check.\n')
        return original(*args)
    monkeypatch.setattr(prose_claims, 'renamed_issues', change)
    report = continuity_report(str(book), 'Coverage')
    assert report['fresh'] is False


def test_accept_refreshes_only_its_own_input_and_rejects_old_report(book):
    from world.manuscript.base import ManuscriptConflict
    report = continuity_report(str(book), 'Coverage')
    finding = report['chapters'][0]['scene_issues'][0]
    result = update_manuscript(str(book), {'action': 'accept_finding', 'book': 'Coverage',
        'finding': finding, 'checks_fingerprint': report['input_fingerprint']})
    assert result['checks_fresh'] is True
    assert result['checks_fingerprint'] == input_fingerprint(str(book), 'Coverage')
    (book / 'codex' / 'novels' / 'Coverage' / 'Opening.md').write_text('External edit.\n')
    with pytest.raises(ManuscriptConflict, match='out of date'):
        update_manuscript(str(book), {'action': 'restore_finding', 'book': 'Coverage',
            'id': finding['id'], 'checks_fingerprint': result['checks_fingerprint']})


def test_atlas_summary_bookkeeping_preserves_saved_check_freshness(book):
    path = book / 'world_summary.json'
    summary = json.loads(path.read_text())
    before = input_fingerprint(str(book), 'Coverage')
    summary['atlas_render'] = {'completed': 1}
    summary['atlas_edition'] = {'paper': 'a4'}
    path.write_text(json.dumps(summary, indent=2))
    assert input_fingerprint(str(book), 'Coverage') == before
    summary['names']['world'] = 'Changed name'
    path.write_text(json.dumps(summary))
    assert input_fingerprint(str(book), 'Coverage') != before
