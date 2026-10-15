import io
from unittest.mock import patch

from PIL import Image

from world.map_key import append_key, catalog_key
from studio_routes.parsers import FileResponse, BinaryResponse
from studio_routes.world_map_reads import _keyed


def test_logarithmic_key_retains_scale_transform():
    from world.map_key import describe
    key = describe({'mode': 'scalar', 'value_scale': {
        'label': 'Flow', 'unit': 'm³/s', 'minimum': 1, 'maximum': 10000,
        'log': True, 'gradient': ['#ffffff', '#000000']}}, 'River flow')
    assert key['scale']['log'] is True


def png():
    out = io.BytesIO()
    Image.new('RGB', (480, 240), (12, 34, 56)).save(out, 'PNG')
    return out.getvalue()


def test_key_preserves_map_pixels_and_positioned_scale():
    result = append_key(png(), {'title': 'Elevation', 'scale': {
        'minimum': -4000, 'maximum': 2000, 'gradient': ['#000000 0%', '#00ff00 80%', '#ffffff 100%']},
        'swatches': [], 'note': ''})
    with Image.open(io.BytesIO(result)) as image:
        assert image.width == 480 and image.height > 240
        assert image.crop((0, 0, 480, 240)).tobytes() == Image.open(io.BytesIO(png())).tobytes()
        assert image.getpixel((22 + 348, 240 + 22 + 34 + 8))[1] > 240


def test_file_key_is_opt_in_and_source_untouched(tmp_path):
    source = tmp_path / 'map.png'
    source.write_bytes(png())
    response = FileResponse(str(source))
    assert _keyed(response, str(tmp_path), 'map', {}, {}, {}) is response
    with patch('world.map_key.catalog_key', return_value={'title': 'Map', 'swatches': [('Class', '#123456')]}):
        keyed = _keyed(response, str(tmp_path), 'map', {}, {}, {'key': ['1']})
    assert isinstance(keyed, BinaryResponse)
    assert source.read_bytes() == png()


def test_embedded_key_passthrough_and_unknown_description():
    views = [{'id': 'tectonics', 'title': 'Tectonics'}, {'id': 'art', 'title': 'Artwork', 'description': 'Illustrated terrain'}]
    with patch('world.map_key._key_view', side_effect=[views[0], views[1]]):
        assert catalog_key('/tmp/world', 'tectonics') is None
        key = catalog_key('/tmp/world', 'art')
    assert key['scale'] is None and not key['swatches']
    assert key['note'] == 'Illustrated terrain'


def test_svg_key_keeps_original_geographic_viewbox_extent():
    import xml.etree.ElementTree as ET
    from world.map_key import append_svg_key
    source = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 300"><path d="M0 0L600 300"/></svg>'
    keyed = ET.fromstring(append_svg_key(source, {'title': 'Vector sheet', 'note': 'Illustrated terrain'}))
    bounds = list(map(float, keyed.attrib['viewBox'].split()))
    assert bounds[:3] == [0, 0, 600]
    assert bounds[3] > 300
    assert keyed.find('{http://www.w3.org/2000/svg}path').attrib['d'] == 'M0 0L600 300'


def test_narrow_unicode_text_wraps_without_losing_words():
    from PIL import ImageDraw
    from world.map_key import _font, _wrap
    text = 'VeryLongUnspacedClassification' * 5 + ' · température 森林 🌊 ' * 8
    draw = ImageDraw.Draw(Image.new('RGB', (480, 240)))
    lines = _wrap(draw, text, _font(16), 316)
    assert ''.join(''.join(lines).split()) == ''.join(text.split())
    assert all(draw.textlength(line, font=_font(16)) <= 316 for line in lines)
    key = {'title': text, 'note': text, 'swatches': [(text, '#123456')],
           'scale': {'label': text, 'unit': 'mm', 'minimum': 0, 'maximum': 100,
                     'gradient': ['#ffffff', '#000000']}}
    output = append_key(png(), key)
    with Image.open(io.BytesIO(output)) as result:
        assert result.width == 480
        assert result.height > 500
    from pathlib import Path
    Path('/tmp/cartovox-key-narrow-480.png').write_bytes(output)


def test_tiny_raster_is_padded_without_resampling():
    source = Image.new('RGB', (48, 24), '#123456')
    out = io.BytesIO()
    source.save(out, 'PNG')
    keyed = append_key(out.getvalue(), {'title': 'Tiny original raster',
        'note': 'Original pixels are retained at their native size.',
        'swatches': [('Long original classification label', '#123456')]})
    with Image.open(io.BytesIO(keyed)) as image:
        assert image.width == 360
        assert image.crop((0, 0, 48, 24)).tobytes() == source.tobytes()
    from pathlib import Path
    Path('/tmp/cartovox-key-tiny-48.png').write_bytes(keyed)


def test_svg_key_uses_actual_saved_feature_styles():
    import xml.etree.ElementTree as ET
    from world.map_key import append_svg_key
    source = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 300"><style>.road { stroke: #123456; stroke-dasharray: 4,3; fill: none; }</style><path class="road" d="M0 0L600 300"/></svg>'
    result = ET.fromstring(append_svg_key(source, {'title': 'Vector'}))
    line = result.find('{http://www.w3.org/2000/svg}line')
    assert '#123456' in line.attrib['style']
    assert 'stroke-dasharray: 4,3' in line.attrib['style']
    assert any(element.text == 'Road / trade route' for element in result.iter())


def test_realm_style_file_identity_and_actual_composited_palette():
    from world.map_key import _key_view
    from world.styles import REALM_PALETTE
    assert _key_view('/tmp/world', 'styles/style_realms.png')['id'] == 'style_realms'
    categories = [{'key': 'wilderness', 'label': 'Wild', 'value': -1, 'color': '#abcdef'},
                  {'key': 'realm_0', 'label': 'Realm 1', 'value': 0, 'color': '#abcdef'}]
    with patch('world.dynamic_map_controls._base_dynamic_map_spec', return_value={'mode': 'categories', 'categories': categories}):
        key = catalog_key('/tmp/world', 'styles/style_realms.png')
    land_pixel = Image.alpha_composite(Image.new('RGBA', (1, 1), (241, 238, 226, 255)),
                 Image.new('RGBA', (1, 1), (*REALM_PALETTE[0], 122))).getpixel((0, 0))[:3]
    assert key['swatches'] == [('Wild', '#f1eee2'), ('Realm 1', '#%02x%02x%02x' % land_pixel)]


def test_realm_style_key_uses_the_colour_the_author_chose():
    from world.map_key import _key_view
    categories = [{'key': 'realm_0', 'label': 'Realm 1', 'value': 0, 'color': '#abcdef'}]
    with patch('world.dynamic_map_controls._base_dynamic_map_spec', return_value={'mode': 'categories', 'categories': categories}), \
            patch('world.nations.author_colours', return_value={0: '#123456'}):
        key = catalog_key('/tmp/world', 'styles/style_realms.png')
    land_pixel = Image.alpha_composite(Image.new('RGBA', (1, 1), (241, 238, 226, 255)),
                 Image.new('RGBA', (1, 1), (0x12, 0x34, 0x56, 122))).getpixel((0, 0))[:3]
    assert key['swatches'] == [('Realm 1', '#%02x%02x%02x' % land_pixel)]


def test_style_key_does_not_read_unrelated_catalog_sources():
    with patch('world.map_catalog.build_map_catalog', side_effect=AssertionError('unrelated read')):
        key = catalog_key('/tmp/world', 'style_ink')
    assert key['title']


def test_saved_biome_key_refresh_preserves_original_and_uses_display_order(tmp_path):
    import numpy as np
    import matplotlib.axes
    from world.biome_display import biome_display_rows
    from studio_routes.world_map_reads import get_world_file
    source = tmp_path / '05_biome_key.png'
    source.write_bytes(png())
    # All classes present, preserving their persisted numeric IDs.
    ids = np.array([list(range(31))] * 4)
    np.savez(tmp_path / 'world_data.npz', land=np.ones_like(ids, dtype=bool), biome_id=ids)
    original_legend = matplotlib.axes.Axes.legend
    observed = []
    def record(self, *args, **kwargs):
        observed.extend(handle.get_label() for handle in kwargs.get('handles', []))
        return original_legend(self, *args, **kwargs)
    with patch.object(matplotlib.axes.Axes, 'legend', record):
        result = get_world_file('fixture', str(tmp_path), {'key': ['1'], 'projection': ['mercator']}, {'path': source.name})
    assert isinstance(result, BinaryResponse)
    assert result.body != png()
    assert observed == [row[1] for _, row in biome_display_rows()]
    assert source.read_bytes() == png()
    assert get_world_file('fixture', str(tmp_path), {}, {'path': source.name}).path == str(source)


def test_historical_biome_key_without_saved_fields_passes_through(tmp_path):
    source = tmp_path / '05_biome_key.png'
    source.write_bytes(png())
    response = FileResponse(str(source))
    assert _keyed(response, str(tmp_path), '05_biome_key.png', {}, {}, {'key': ['1']}) is response
    assert source.read_bytes() == png()


def test_key_keeps_a_projected_sheet_transparent_outside_its_outline():
    # Equal Earth and Robinson sheets are transparent beyond the globe.
    source = Image.new('RGBA', (480, 240), (0, 0, 0, 0))
    source.paste((12, 34, 56, 255), (120, 0, 360, 240))
    out = io.BytesIO()
    source.save(out, 'PNG')
    keyed = append_key(out.getvalue(), {'title': 'Soils', 'swatches': [('Loam', '#123456')], 'note': ''})
    with Image.open(io.BytesIO(keyed)) as image:
        assert image.mode == 'RGBA'
        assert image.crop((0, 0, 480, 240)).tobytes() == source.tobytes()
        assert image.getpixel((5, 250))[3] == 255  # the band is opaque paper


def test_svg_key_keeps_the_drawing_bytes_and_namespaces():
    import xml.etree.ElementTree as ET
    from world.map_key import append_svg_key
    drawing = (b'<path class="land" d="M0 0L600 300"/>\n  <text><textPath xlink:href="#n">Name</textPath></text>\n')
    source = (b'<?xml version="1.0" encoding="UTF-8"?>\n<!-- drawn by CartoVox -->\n'
              b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
              b'version="1.1" viewBox="0 0 600 300" width="600" height="300">\n'
              b'<style>.land { fill: #f3efe6; }</style>\n  ' + drawing + b'</svg>\n')
    keyed = append_svg_key(source, {'title': 'Vector sheet', 'note': 'Café & 森林'})
    assert b'ns0:' not in keyed and b'ns1:' not in keyed
    assert keyed.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n<!-- drawn by CartoVox -->\n')
    assert drawing in keyed and keyed.endswith(b'</svg>\n')
    root = ET.fromstring(keyed)
    box = list(map(float, root.get('viewBox').split()))
    assert box[:3] == [0, 0, 600] and box[3] > 300
    assert float(root.get('height')) == box[3] and root.get('width') == '600'
    assert any(element.text == 'Café & 森林' for element in root.iter('{http://www.w3.org/2000/svg}text'))
    assert root.find('{http://www.w3.org/2000/svg}rect').get('fill') == '#f4efe4'


def test_svg_key_without_a_viewbox_uses_its_size_or_passes_through():
    import xml.etree.ElementTree as ET
    from world.map_key import append_svg_key
    sized = b'<svg xmlns="http://www.w3.org/2000/svg" width="600px" height="300px"><path d="M0 0"/></svg>'
    root = ET.fromstring(append_svg_key(sized, {'title': 'Vector'}))
    box = list(map(float, root.get('viewBox').split()))
    assert box[:3] == [0, 0, 600] and box[3] > 300
    assert root.get('height') == ('%.4f' % box[3]).rstrip('0').rstrip('.') + 'px'
    unsized = b'<svg xmlns="http://www.w3.org/2000/svg" width="100%"><path d="M0 0"/></svg>'
    assert append_svg_key(unsized, {'title': 'Vector'}) == unsized
