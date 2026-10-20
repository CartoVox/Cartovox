"""Coastal stress diagnostics retain the actual terrain and topology facts."""
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from world.analysis import label_components
from world.preview import generate_preview
from world.sphere import Grid
from world.topology_sensitivity import _labels, coastline_sensitivity


def stress(land):
    grid = SimpleNamespace(h=land.shape[0], w=land.shape[1],
                           cell_area_km2=np.full(land.shape, 1e6))
    before = land.copy()
    result = coastline_sensitivity(grid, land)
    np.testing.assert_array_equal(land, before)
    return result


def test_thin_bridge_splits_large_cores_without_altering_the_world():
    land = np.zeros((10, 20), dtype=bool)
    land[2:8, 2:8] = land[2:8, 12:18] = True
    land[4, 8:12] = True
    result = stress(land)
    assert result['sensitive']
    assert result['split_landmass_count'] == 1
    assert result['joined_landmass_group_count'] == 0
    # Each 4x4 inset square also retains its attachment cell at the bridge.
    assert result['split_secondary_core_share'] == pytest.approx(17 / 76)


def test_narrow_strait_joins_large_original_landmasses():
    land = np.zeros((10, 20), dtype=bool)
    land[2:8, 2:9] = land[2:8, 10:17] = True
    result = stress(land)
    assert result['split_landmass_count'] == 0
    assert result['joined_landmass_group_count'] == 1
    assert result['joined_secondary_land_share'] == .5


def test_wide_bridge_and_strait_are_stable():
    land = np.zeros((16, 30), dtype=bool)
    land[3:12, 2:10] = land[3:12, 17:25] = True
    assert not stress(land)['sensitive']
    land[5:9, 10:17] = True
    assert not stress(land)['sensitive']


def test_tiny_islands_are_not_reported_as_split_continents():
    land = np.zeros((10, 20), dtype=bool)
    land[3, 3:12] = True
    assert not stress(land)['sensitive']


@pytest.mark.parametrize('fill', [False, True])
def test_empty_and_full_masks_have_no_spurious_connections(fill):
    assert not stress(np.full((10, 20), fill))['sensitive']


def test_diagnostic_labelling_matches_existing_four_connected_wrapped_graph():
    grid = Grid(24, 12, 6371)
    rng = np.random.default_rng(60613)
    for _ in range(5):
        mask = rng.random((12, 24)) > .5
        before, _ = label_components(grid, mask)
        actual, _ = _labels(mask)
        # Labels have different identifiers; compare membership exactly.
        for identifier in np.unique(before[mask]):
            region = before == identifier
            assert len(np.unique(actual[region])) == 1
            np.testing.assert_array_equal(actual == actual[region][0], region)
    polar = np.zeros((12, 24), dtype=bool)
    polar[0, 5] = polar[-1, 5] = True
    actual, _ = _labels(polar)
    assert actual[0, 5] != actual[-1, 5]
    seam = np.zeros((12, 24), dtype=bool)
    seam[5, 0] = seam[5, -1] = True
    actual, _ = _labels(seam)
    assert actual[5, 0] == actual[5, -1]


def test_seam_placement_does_not_change_sensitivity():
    land = np.zeros((10, 20), dtype=bool)
    land[2:8, 2:9] = land[2:8, 10:17] = True
    expected = stress(land)
    for shift in range(20):
        assert stress(np.roll(land, shift, axis=1)) == expected


def test_fast_shortlist_does_not_run_diagnostics():
    with patch('world.topology_sensitivity.coastline_sensitivity') as measure:
        coarse = generate_preview(60613, width=240, height=120, include_image=False)
    measure.assert_not_called()
    assert 'coastline_sensitivity' not in coarse['preview']


def test_detail_diagnostic_leaves_metrics_and_terrain_unchanged():
    detail = generate_preview(60613, tier='sketch', include_image=False)
    raw = generate_preview(60613, width=360, height=180, include_image=False)
    assert detail['metrics'] == raw['metrics']
    assert detail['stats'] == raw['stats']
    diagnostic = detail['preview']['coastline_sensitivity']
    assert diagnostic['available'] is True
    assert diagnostic['resolution'] == [360, 180]
    assert diagnostic['sensitive']
    assert diagnostic['note'] in detail['preview']['note']


@pytest.mark.parametrize('backend', ['opencv', 'allocation'])
def test_optional_diagnostic_failure_keeps_the_native_preview_and_facts(backend):
    import cv2

    expected = generate_preview(60613, width=360, height=180)
    failure = cv2.error('native backend failed') if backend == 'opencv' else MemoryError('scratch allocation failed')
    with patch('world.topology_sensitivity._labels', side_effect=failure):
        actual = generate_preview(60613, tier='sketch')
    assert actual['metrics'] == expected['metrics']
    assert actual['stats'] == expected['stats']
    assert actual['thumbnail'] == expected['thumbnail']
    diagnostic = actual['preview']['coastline_sensitivity']
    assert diagnostic['available'] is False
    assert diagnostic['sensitive'] is None
    assert diagnostic['resolution'] == [360, 180]
    assert diagnostic['note'] in actual['preview']['note']
    assert not any(key in diagnostic for key in ('split_landmass_count', 'joined_landmass_group_count'))


def test_stable_diagnostic_is_available_and_not_confused_with_failed_analysis():
    diagnostic = generate_preview(7, tier='sketch', include_image=False)['preview']['coastline_sensitivity']
    assert diagnostic['available'] is True
    assert diagnostic['sensitive'] is False
    assert diagnostic['note'] is None


def test_cancellation_is_never_swallowed_by_optional_diagnostics():
    from world.jobs import GenerationCancelled

    with patch('world.topology_sensitivity.coastline_sensitivity', side_effect=GenerationCancelled('cancelled')):
        with pytest.raises(GenerationCancelled):
            generate_preview(60613, tier='sketch', include_image=False)


def test_actual_structure_errors_are_not_softened_to_diagnostic_failures():
    with patch('world.preview.structure_for_config', side_effect=RuntimeError('bad structure')):
        with pytest.raises(RuntimeError, match='bad structure'):
            generate_preview(60613, tier='sketch', include_image=False)


def test_invalid_mask_geometry_is_rejected():
    grid = Grid(24, 12, 6371)
    with pytest.raises(ValueError):
        coastline_sensitivity(grid, np.zeros((11, 24)))
