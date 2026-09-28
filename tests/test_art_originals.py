"""Imported artwork keeps its original resolution without unbounded memory or disk."""
import base64
import io
import os
import struct
import time
import zlib

import numpy as np
from PIL import Image
import pytest

from world import map_art, map_documents as docs, render_studio as rs
from test_render_studio import world  # shared small saved-world fixture
from test_map_objects import item


def data_url(image, format='PNG'):
    stream = io.BytesIO()
    image.save(stream, format=format)
    kind = {'PNG': 'png', 'JPEG': 'jpeg', 'WEBP': 'webp', 'GIF': 'gif'}[format]
    return f'data:image/{kind};base64,' + base64.b64encode(stream.getvalue()).decode()


def checkerboard(width, height, square=1):
    """Detail a working copy cannot hold: one-pixel squares blur to grey at 512."""
    yy, xx = np.indices((height, width))
    on = ((yy // square + xx // square) % 2).astype(np.uint8) * 255
    return Image.fromarray(np.stack([on, on, on, np.full_like(on, 255)], axis=-1), 'RGBA')


def declared_png(width, height):
    """A tiny PNG whose header declares a huge canvas: a decompression bomb."""
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    raw = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(b'\x00' * 8)) + chunk(b'IEND', b'')
    return 'data:image/png;base64,' + base64.b64encode(raw).decode()


def asset(kept, identifier='art-1'):
    row = {'id': identifier, 'name': 'Stamp', 'pack': '', 'tags': '', 'data': kept['data']}
    if kept['original']:
        row['original'] = kept['original']
    return row


def test_a_large_image_keeps_its_original_and_a_working_copy(tmp_path):
    kept = docs.store_original(tmp_path, data_url(checkerboard(2000, 1000)))
    assert kept['original']['side'] == 2000 and kept['note'] == ''
    stored = tmp_path / 'map_documents' / kept['original']['file']
    with Image.open(stored) as image:
        assert image.size == (2000, 2000)
        # Centred on a square canvas, as the editor places the working copy.
        assert image.getpixel((0, 0))[3] == 0 and image.getpixel((1000, 1000))[3] == 255
    working, size = map_art.decode(kept['data'])
    assert working.size == (512, 512) and size <= map_art.MAX_ASSET_BYTES
    assert map_art.clean_assets([asset(kept)])[0]['original'] == kept['original']
    # The same image again is the same file, not a second copy.
    again = docs.store_original(tmp_path, data_url(checkerboard(2000, 1000)))
    assert again['original'] == kept['original']
    assert len(list((tmp_path / 'map_documents').glob('original-*'))) == 1


def test_an_image_no_larger_than_a_working_copy_needs_no_original(tmp_path):
    kept = docs.store_original(tmp_path, data_url(checkerboard(300, 200).convert('RGB'), 'JPEG'))
    assert kept['original'] is None
    assert map_art.decode(kept['data'])[0].size == (300, 300)
    assert not (tmp_path / 'map_documents').exists() or not list((tmp_path / 'map_documents').iterdir())


def test_images_beyond_the_largest_original_are_reduced_and_say_so(tmp_path):
    kept = docs.store_original(tmp_path, data_url(Image.new('RGBA', (5000, 40), (200, 30, 30, 255))))
    assert kept['original']['side'] == map_art.ORIGINAL_SIDE
    assert '5,000 × 40' in kept['note'] and '4,096' in kept['note']


@pytest.mark.parametrize('data, message', [
    (declared_png(20000, 20000), 'million pixels'),
    (declared_png(20000, 10), '20,000 × 10 pixels'),
    (declared_png(9000, 9000), 'million pixels'),
    ('data:image/png;base64,' + 'A' * (map_art.ORIGINAL_FILE_BYTES * 4 // 3 + 100), 'at most 24 MiB'),
    (data_url(Image.new('RGB', (600, 600)), 'GIF').replace('image/gif', 'image/png'), 'PNG, JPEG or WebP'),
    ('data:text/plain;base64,aGVsbG8=', 'PNG, JPEG or WebP'),
    ('data:image/png;base64,not base64!', 'base64'),
])
def test_bombs_and_absurd_files_are_refused_before_decoding(tmp_path, data, message):
    with pytest.raises(ValueError, match=message):
        docs.store_original(tmp_path, data)
    assert not list(tmp_path.rglob('original-*'))


def test_animated_images_are_refused(tmp_path):
    frames = [Image.new('RGBA', (600, 600), color) for color in ((255, 0, 0, 255), (0, 0, 255, 255))]
    stream = io.BytesIO()
    frames[0].save(stream, format='PNG', save_all=True, append_images=frames[1:])
    with pytest.raises(ValueError, match='Animated'):
        docs.store_original(tmp_path, 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode())


def test_the_store_budget_is_shared_with_the_projects_maps(tmp_path, monkeypatch):
    monkeypatch.setattr(docs, 'MAX_STORE_BYTES', 10_000)
    with pytest.raises(ValueError, match='exceed 256 MiB'):
        docs.store_original(tmp_path, data_url(checkerboard(1200, 1200, 3)))


def test_original_references_are_strict():
    base = asset({'data': data_url(Image.new('RGBA', (8, 8))), 'original': None})
    for original in ({'file': 'original-abc.png', 'side': 1024}, {'file': 'original-' + '0' * 64 + '.png', 'side': 512},
                     {'file': 'original-' + '0' * 64 + '.png', 'side': 5000},
                     {'file': '../original-' + '0' * 64 + '.png', 'side': 1024},
                     {'file': 'original-' + '0' * 64 + '.png', 'side': 1024, 'extra': 1}):
        with pytest.raises(ValueError, match='original'):
            map_art.clean_assets([{**base, 'original': original}])


def _stamp_render(world, appearance, width):
    plan = rs.plan(world, resolution=width, layers=['objects'], appearance=appearance)
    source = rs.Source(world)
    sheet = np.zeros((width // 2, width, 4), dtype=np.uint8)
    cache = {}
    for tile in rs.tile_grid(width, 512):
        sheet[tile['y']:tile['y'] + tile['height'], tile['x']:tile['x'] + tile['width']] = \
            rs.render_tile(source, plan, 'objects', tile, cache=cache)
    return sheet


def test_large_stamps_draw_from_the_original_and_small_ones_as_before(world):
    kept = docs.store_original(world, data_url(checkerboard(2048, 2048)))
    with_original = asset(kept)
    working_only = {k: v for k, v in with_original.items() if k != 'original'}
    big = [item(kind='art', asset='art-1', size=50, x=50, y=50)]
    # Drawn about 2,048 pixels across: the original's squares survive, the
    # working copy's are a grey blur.
    sharp = _stamp_render(world, {'assets': [with_original], 'objects': big}, 4096)
    soft = _stamp_render(world, {'assets': [working_only], 'objects': big}, 4096)
    middle = (slice(900, 1100), slice(1950, 2150))
    assert sharp[middle][..., 0].std() > 90 > soft[middle][..., 0].std() * 2
    # Drawn smaller than the working copy: the same pixels as ever.
    small = [item(kind='art', asset='art-1', size=10, x=50, y=50)]
    assert np.array_equal(_stamp_render(world, {'assets': [with_original], 'objects': small}, 1024),
                          _stamp_render(world, {'assets': [working_only], 'objects': small}, 1024))
    # An original this project does not hold (a copy from another world):
    # the working copy stands in and nothing fails.
    for path in (docs._folder(world)).glob('original-*'):
        path.unlink()
    assert np.array_equal(_stamp_render(world, {'assets': [with_original], 'objects': big}, 4096), soft)


def test_decoded_levels_stay_within_their_pixel_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(map_art, 'LEVEL_CACHE_PIXELS', 2048 * 2048 + 1024 * 1024)
    assets = []
    for index in range(4):
        kept = docs.store_original(tmp_path, data_url(checkerboard(2048 + index, 2048, 2 + index)))
        assets.append(asset(kept, f'art-{index}'))
    reader = map_art.ArtReader(assets, tmp_path / 'map_documents')
    for index in range(4):
        for drawn in (600, 1500, 3000):
            image = reader(f'art-{index}', drawn)
            assert image.width == min(-(-drawn // map_art.LEVEL_STEP) * map_art.LEVEL_STEP, 2048 + index)
            assert reader.pixels <= map_art.LEVEL_CACHE_PIXELS
    assert reader('art-0', 100).size == (512, 512)


def test_unsaved_originals_survive_their_grace_and_saved_ones_survive_pruning(world):
    kept = docs.store_original(world, data_url(checkerboard(1000, 1000)))
    stray = docs.store_original(world, data_url(checkerboard(900, 900, 2)))
    folder = docs._folder(world)
    settings = {'base': 'full', 'layers': ['objects'], 'appearance': {'assets': [asset(kept)]}}
    docs.save_document(world, {'id': 'composition', 'revision': 0, 'name': 'Map', 'settings': settings})
    assert (folder / stray['original']['file']).exists()  # within its grace
    old = time.time() - map_art.ORIGINAL_GRACE_SECONDS - 60
    for reference in (kept, stray):
        os.utime(folder / reference['original']['file'], (old, old))
    document = docs.read_document(world, 'composition')
    assert document['settings']['appearance']['assets'][0]['original'] == kept['original']
    docs.save_document(world, {'id': 'composition', 'revision': 1, 'name': 'Map renamed', 'settings': settings})
    assert (folder / kept['original']['file']).exists()
    assert not (folder / stray['original']['file']).exists()


def test_the_map_documents_route_keeps_originals(world):
    from studio_routes import world_actions
    response = world_actions.post_map_document('w', world, {'action': 'original',
                                                            'data': data_url(checkerboard(800, 800))}, {})
    assert response.status == 200 and response.body['original']['side'] == 800
    refused = world_actions.post_map_document('w', world, {'action': 'original', 'data': declared_png(20000, 10)}, {})
    assert refused.status == 400 and 'pixels' in refused.body['error']


def test_scene_backups_carry_originals(tmp_path, monkeypatch):
    from world import scene_projects as scenes
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Originals')
    folder = scenes.resolve(scene['id'])
    kept = docs.store_original(folder, data_url(checkerboard(700, 700)))
    value = docs.read_document(folder, 'composition')
    value['settings']['appearance']['assets'] = [asset(kept)]
    value['settings']['appearance']['objects'] = [item(kind='art', asset='art-1')]
    docs.save_document(folder, value)
    restored = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    copy = scenes.resolve(restored['id']) / 'map_documents' / kept['original']['file']
    assert copy.read_bytes() == (folder / 'map_documents' / kept['original']['file']).read_bytes()


def test_a_sheet_crowded_with_large_art_shrinks_every_reduction_to_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(map_art, 'LEVEL_CACHE_PIXELS', 3 * 1024 * 1024)
    assets = [asset(docs.store_original(tmp_path, data_url(checkerboard(2048, 2048, 2 + i))), f'art-{i}')
              for i in range(3)]
    # Three artworks drawn at 2,000 pixels, one also at 1,100: copies within a
    # factor of two share one reduction, and all three fit the budget together.
    demands = [(f'art-{i}', 2000) for i in range(3)] + [('art-0', 1100)]
    reader = map_art.ArtReader(assets, tmp_path / 'map_documents', demands)
    sizes = {reader(identifier, drawn).width for identifier, drawn in demands}
    assert sizes == {1024} and reader.pixels <= map_art.LEVEL_CACHE_PIXELS
    assert len(reader.levels) == 3  # each decoded once, never evicted
    # Plenty of room: each is drawn from its own size.
    monkeypatch.setattr(map_art, 'LEVEL_CACHE_PIXELS', 64 * 1024 * 1024)
    roomy = map_art.ArtReader(assets, tmp_path / 'map_documents', demands)
    assert roomy('art-1', 2000).width == 2048 and roomy('art-0', 1100).width == 2048


def _svg_images(document):
    import xml.etree.ElementTree as ET
    return {el.get('id'): el.get('href') for el in ET.fromstring(document).iter('{http://www.w3.org/2000/svg}image')
            if el.get('id')}


def test_svg_exports_embed_the_original_at_the_size_it_is_drawn(world, tmp_path):
    """C-13: an objects SVG carries the artist's pixels, not the 512-pixel working copy."""
    from world import map_objects, cartography
    kept = docs.store_original(world, data_url(checkerboard(2048, 2048)))
    folder = docs._folder(world)
    big = cartography.clean_appearance({'assets': [asset(kept)], 'objects': [item(kind='art', asset='art-1', size=40)]},
                                       rs.LAYER_IDS)
    href = _svg_images(map_objects.svg_document(big, 4096, 2048, folder))['asset-art-1']
    embedded = Image.open(io.BytesIO(base64.b64decode(href.split(',', 1)[1])))
    # Drawn 1,638 pixels across: the original reduced to that, rounded up to its step.
    assert embedded.size == (1792, 1792)
    # Drawn no larger than a working copy, or with no folder to read from, or
    # without an original: the working copy, byte for byte, as before.
    small = cartography.clean_appearance({'assets': [asset(kept)], 'objects': [item(kind='art', asset='art-1', size=5)]},
                                         rs.LAYER_IDS)
    assert _svg_images(map_objects.svg_document(small, 4096, 2048, folder))['asset-art-1'] == kept['data']
    assert _svg_images(map_objects.svg_document(big, 4096, 2048))['asset-art-1'] == kept['data']
    working = {**big, 'assets': [{k: v for k, v in asset(kept).items() if k != 'original'}]}
    assert map_objects.svg_document(working, 4096, 2048, folder) == map_objects.svg_document(working, 4096, 2048)
    # Through a real render bundle.
    manifest = rs.render(world, str(tmp_path / 'bundle'), resolution=4096, layers=['objects'], appearance=big)
    assert manifest['object_svg'] == 'objects.svg'
    href = _svg_images((tmp_path / 'bundle' / 'objects.svg').read_text())['asset-art-1']
    assert href != kept['data'] and len(href) > len(kept['data'])
