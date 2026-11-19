"""The selected detail preview follows Studio's build grid, not a fixed Quick grid."""
import dataclasses
from unittest.mock import patch

import pytest

from studio_routes.actions import post_preview
from world.generation_quality import enforce_studio_quality
from world.metrics import structural_metrics
from world.presets import get_preset_config
from world.preview import generate_preview, structure_for_config


@pytest.mark.parametrize('tier', ['sketch', 'quick', 'full'])
def test_build_detail_uses_the_committed_grid_and_its_measurements(tier):
    # This seed's coarse preview and larger grids join continents differently.
    # Deliberately supply an obsolete preview size: the chosen tier must win.
    seed = 1808296636
    cfg, _ = enforce_studio_quality(
        dataclasses.replace(get_preset_config('balanced'), seed=seed), tier=tier)
    grid, _, elevation, land = structure_for_config(cfg, seed)
    expected = structural_metrics(grid, land, elevation)
    preview = generate_preview(seed, width=96, height=48, tier=tier, include_image=False)
    assert preview['preview']['tier'] == tier
    assert preview['preview']['resolution'] == [cfg.width, cfg.height]
    for field in ('largest_land_share', 'major_continent_count', 'land_fraction'):
        assert preview['metrics'][field] == expected[field]


def test_search_and_legacy_preview_sizes_stay_small():
    preview = generate_preview(991, width=96, height=48, include_image=False)
    assert preview['preview']['resolution'] == [96, 48]
    assert preview['preview']['tier'] is None


@pytest.mark.parametrize('brief', [None, {'thesis': 'A mountainous world'}])
def test_preview_route_forwards_tier_without_losing_structural_inputs(brief):
    metrics = generate_preview(991, width=72, height=36, include_image=False)['metrics']
    with patch('world.preview.generate_preview', return_value={'metrics': metrics}) as draw:
        response = post_preview(dict(seed=991, brief=brief, tier='sketch',
                                     overrides={'n_plates': 9}), {}, {})
    assert response.status == 200
    assert draw.call_args.kwargs['tier'] == 'sketch'
    assert draw.call_args.kwargs['overrides']['n_plates'] == 9


@pytest.mark.parametrize('tier', ['unknown', {}, False])
def test_preview_refuses_unknown_tiers(tier):
    with patch('world.preview.generate_preview') as draw:
        response = post_preview(dict(seed=991, tier=tier), {}, {})
    assert response.status == 400
    draw.assert_not_called()


def test_picture_scale_covers_the_screen_without_passing_the_cap():
    from world.preview import LIT_RELIEF_SCALE, MAX_PICTURE_WIDTH, picture_scale

    assert picture_scale(720) == LIT_RELIEF_SCALE
    assert picture_scale(720, 'wide') == LIT_RELIEF_SCALE
    assert picture_scale(720, 1440) == 2
    assert picture_scale(720, 3400) == 4  # a 2560 screen at 2x: 1,700 px box
    assert picture_scale(1440, 3400) == MAX_PICTURE_WIDTH // 1440
    assert picture_scale(360, 200) == 1


def test_a_picture_for_the_screen_changes_the_picture_not_the_measurements():
    import base64
    import io

    from PIL import Image

    small = generate_preview(991, width=96, height=48)
    large = generate_preview(991, width=96, height=48, picture_width=400)
    assert small['metrics'] == large['metrics'] and small['stats'] == large['stats']
    width = Image.open(io.BytesIO(base64.b64decode(large['thumbnail'].split(',', 1)[1]))).width
    assert width == 96 * 5
