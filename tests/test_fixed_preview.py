"""Fixed-light cards communicate beam geometry without inventing climate."""
from unittest.mock import patch
from dataclasses import replace
import numpy as np
from PIL import Image
from world.config import CONFIG
from world.sphere import Grid
from world.preview import generate_preview, shade_fixed_illumination


def test_rotating_preview_thumbnail_and_metrics_are_exactly_unchanged():
    normal = generate_preview(991, width=72, height=36)
    explicit = generate_preview(991, width=72, height=36,
                                overrides={'illumination_mode': 'rotating',
                                           'substellar_lon_deg': 80})
    assert normal['thumbnail'] == explicit['thumbnail']
    assert normal['metrics'] == explicit['metrics']
    assert normal['stats'] == explicit['stats']
    assert normal['preview'] == explicit['preview']
    image = Image.new('RGB', (72,36), 'gray')
    grid = Grid(72,36,CONFIG.radius_km)
    assert shade_fixed_illumination(image, grid, CONFIG) is image


def test_moved_star_changes_shading_without_changing_geography_or_solving_climate():
    with patch('world.card_climate.solve', side_effect=AssertionError('unexpected climate solve')):
        first = generate_preview(991,width=72,height=36,
                                 overrides={'illumination_mode':'fixed','substellar_lon_deg':0})
        moved = generate_preview(991,width=72,height=36,
                                 overrides={'illumination_mode':'fixed','substellar_lon_deg':90})
    assert first['thumbnail'] != moved['thumbnail']
    assert first['stats'] == moved['stats']
    assert first['metrics'] == moved['metrics']
    assert first['preview']['illumination']['substellar_lon_deg'] == 0
    assert moved['preview']['illumination']['substellar_lon_deg'] == 90
    assert 'geometry only' in first['preview']['note']
    assert 'not temperature or rainfall' in first['preview']['illumination']['climate']


def test_projected_beam_paints_warm_day_and_blue_night_at_opposite_points():
    cfg = replace(CONFIG, illumination_mode='fixed',substellar_lat_deg=0,substellar_lon_deg=0)
    grid = Grid(72,36,cfg.radius_km)
    image = Image.new('RGB',(72,36),(100,100,100))
    pixels = np.asarray(shade_fixed_illumination(image,grid,cfg))
    day = np.unravel_index(np.argmin(grid.lat2d_deg**2 + grid.lon2d_deg**2), (36,72))
    night = np.unravel_index(np.argmin(grid.lat2d_deg**2 + (abs(grid.lon2d_deg)-180)**2), (36,72))
    assert pixels[day][0] > pixels[day][2]
    assert pixels[night][2] > pixels[night][0]
    assert pixels[night].mean() < pixels[day].mean()
