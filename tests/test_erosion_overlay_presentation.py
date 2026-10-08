"""Erosion colours occupy the same projected/turned ground as the base map."""
import io

import numpy as np
import pytest
from PIL import Image

from studio_routes.world_reference_reads import get_erosion_overlay
from world.erosion_lab import overlay_image
from world.presentation import project_image, turn_source


@pytest.mark.parametrize('projection', ['equirectangular', 'equal-earth', 'gott', 'mercator', 'waterman'])
@pytest.mark.parametrize('centre', [0, 90])
def test_overlay_pixels_follow_the_shared_projection_and_meridian(monkeypatch, tmp_path, projection, centre):
    field = np.zeros((32, 64))
    field[5:25, 6:28] = np.linspace(-2, 3, 22)
    overlay = {'field': field, 'land': field != 0, 'signed': True}
    monkeypatch.setattr('world.erosion_lab.overlay_field', lambda *a, **kw: overlay)
    response = get_erosion_overlay('test', str(tmp_path), {
        'key': ['hillslope'], 'projection': [projection], 'centre': [str(centre)],
    }, {})
    assert response.status == 200
    with Image.open(io.BytesIO(response.body)) as image:
        actual = np.asarray(image)
    expected = np.asarray(project_image(turn_source(overlay_image(overlay), centre), projection))
    np.testing.assert_array_equal(actual, expected)
    assert actual[..., 3].max() > 0
    assert actual[..., 3].min() == 0
    assert not list(tmp_path.iterdir()), 'Previewing does not write to the saved world'


@pytest.mark.parametrize('centre', ['nan', 'inf', '-inf', 'bad'])
def test_invalid_overlay_meridians_return_a_recoverable_error(tmp_path, centre):
    response = get_erosion_overlay('test', str(tmp_path), {'centre': [centre]}, {})
    assert response.status == 400
    assert response.body['error']
