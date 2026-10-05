"""Globe sampling must close its edges without changing the flat atlas."""
import io

import numpy as np
from PIL import Image, ImageDraw

from world.globe_texture import spherical_pixels
from studio_routes.world_map_reads import _projected
from studio_routes.parsers import BinaryResponse, FileResponse


def png(image):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def test_ocean_seam_closes_and_coasts_and_interior_stay_intact():
    pixels = np.zeros((180, 360, 3), dtype=np.uint8)
    pixels[:] = np.arange(360, dtype=np.uint16)[None, :, None] % 256
    land = np.zeros((180, 360), dtype=bool)
    land[90:110, 0:12] = True  # coastline at the seam must never be blended away
    original = Image.fromarray(pixels)
    result = np.asarray(spherical_pixels(original, land))
    np.testing.assert_array_equal(result[50:70, 0], result[50:70, -1])
    np.testing.assert_array_equal(result[90:110, :, :3], pixels[90:110])
    np.testing.assert_array_equal(result[20:160, 10:-10, :3], pixels[20:160, 10:-10])
    np.testing.assert_array_equal(np.asarray(original), pixels)


def test_each_pole_is_one_colour_without_a_longitude_pinwheel():
    pixels = np.zeros((180, 360, 3), dtype=np.uint8)
    pixels[:, :180] = (40, 80, 120)
    pixels[:, 180:] = (160, 200, 240)
    result = np.asarray(spherical_pixels(Image.fromarray(pixels), None))
    for row in (0, -1):
        assert np.unique(result[row], axis=0).shape[0] == 1
        assert tuple(result[row, 0, :3]) == (100, 140, 180)
    # The filter is confined to three degrees at each pole.
    np.testing.assert_array_equal(result[3:-3, :, :3], pixels[3:-3])


def test_globe_route_strips_caption_and_ignores_flat_projection_and_turn(tmp_path):
    from PIL.PngImagePlugin import PngInfo
    source = tmp_path / 'relief.png'
    clean = tmp_path / 'projection_sources' / 'relief.png'
    clean.parent.mkdir()
    pixels = np.zeros((180, 360, 3), dtype=np.uint8)
    pixels[:] = (40, 90, 160)
    pixels[20:160, 30:140] = (180, 180, 80)
    Image.fromarray(pixels).save(clean)
    captioned = Image.fromarray(pixels.copy())
    ImageDraw.Draw(captioned).rectangle((0, 0, 360, 39), fill='black')
    info = PngInfo()
    info.add_text('atlas_caption', 'Physical map')
    captioned.save(source, pnginfo=info)
    np.savez(tmp_path / 'world_data.npz', land=np.zeros((18, 36), dtype=bool))
    response = _projected(FileResponse(str(source)), str(tmp_path),
                          {'globe': ['1'], 'projection': ['equal-earth'], 'centre_lon': ['70']})
    assert isinstance(response, BinaryResponse)
    with Image.open(io.BytesIO(response.body)) as image:
        assert image.size == (360, 180)
        assert tuple(np.asarray(image)[10, 180, :3]) == (40, 90, 160)
        assert tuple(np.asarray(image)[60, 60, :3]) == (180, 180, 80)
    assert source.read_bytes() != response.body
    assert _projected(FileResponse(str(source)), str(tmp_path), {}).path == str(source)


def test_globe_route_crops_chart_frame_exactly_once(tmp_path, monkeypatch):
    from world import map_frame
    source = tmp_path / 'chart.png'
    pixels = np.zeros((100, 200, 3), dtype=np.uint8)
    pixels[10:90, 20:180] = (40, 90, 160)
    Image.fromarray(pixels).save(source)
    monkeypatch.setattr(map_frame, 'plate_frame', lambda *_: dict(x0=.1, y0=.1, x1=.9, y1=.9))
    response = _projected(FileResponse(str(source)), str(tmp_path), {'globe': ['1']})
    with Image.open(io.BytesIO(response.body)) as image:
        assert image.size == (160, 80)
        assert np.all(np.asarray(image)[..., :3] == (40, 90, 160))
