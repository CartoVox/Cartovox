"""Partial atlas jobs keep canon warnings and progress never runs backwards."""
import json

import pytest

from world.atlas_job_runners import PdfAtlasSpec, run_pdf_atlas


class Handle:
    def __init__(self):
        self.fractions = []
        self.error = None
        self.completed = False

    def progress(self, fraction, message):
        self.fractions.append(fraction)

    def cancel(self):
        pass

    def stop_requested(self):
        return False

    def log(self, message):
        pass

    def fail(self, error, message):
        self.error = error

    def complete(self, message, **kwargs):
        self.completed = True


def setup_job(tmp_path, monkeypatch, result):
    from world import deferred_atlas, pdf_atlas
    (tmp_path / 'world_summary.json').write_text(json.dumps({'atlas_plates': [{'file': 'old'}]}))
    (tmp_path / 'world.json').write_text(json.dumps({'health': {'maps_stale': True}}))
    monkeypatch.setattr(pdf_atlas, 'atlas_plan', lambda *a, **k: {
        'source_fingerprint': 'reviewed', 'freshness': {'not_drawn': 1}})
    def saved(*args, **kwargs):
        for fraction in (0, .5, 1):
            kwargs['progress_callback'](fraction, 'Saved sheets')
        return result
    def deferred(*args, **kwargs):
        for fraction in (0, .5, 1):
            kwargs['progress_callback'](fraction, 'Deferred sheets')
        return {'deferred': []}
    monkeypatch.setattr(deferred_atlas, 'render_saved_atlas_variants', saved)
    monkeypatch.setattr(deferred_atlas, 'render_deferred_atlas', deferred)
    def export(*args, **kwargs):
        kwargs['progress'](1, 'Bound')
        return {'path': 'atlas.pdf', 'bytes': 1, 'source_fingerprint': 'reviewed', 'edition': 'current'}
    monkeypatch.setattr(pdf_atlas, 'export_pdf_atlas', export)
    return Handle()


@pytest.mark.parametrize('result', [
    {'completed_plate_count': 1, 'requested_plate_count': 2, 'skipped': ['second']},
    {'completed_plate_count': 1, 'requested_plate_count': 2, 'skipped': []},
    {'completed_plate_count': 2, 'requested_plate_count': 2, 'skipped': ['second']},
])
def test_partial_refresh_never_clears_canon_warning(tmp_path, monkeypatch, result):
    handle = setup_job(tmp_path, monkeypatch, result)
    run_pdf_atlas(handle, PdfAtlasSpec(str(tmp_path), 'a4', True, 'margins', refresh=True))
    assert json.loads((tmp_path / 'world.json').read_text())['health']['maps_stale'] is True
    assert handle.error is not None and not handle.completed


def test_progress_is_monotonic_across_both_refresh_passes_and_binding(tmp_path, monkeypatch):
    handle = setup_job(tmp_path, monkeypatch, {'completed_plate_count': 2, 'requested_plate_count': 2})
    run_pdf_atlas(handle, PdfAtlasSpec(str(tmp_path), 'a4', True, 'margins', refresh=True))
    assert handle.completed and not handle.error
    assert handle.fractions == sorted(handle.fractions)
    assert handle.fractions[0] == 0 and handle.fractions[-1] == 1
    assert json.loads((tmp_path / 'world.json').read_text())['health']['maps_stale'] is False
