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
        band = image.crop((0, 240, 480, image.height)).convert('RGB')
        pixels = [(x, band.getpixel((x, y))) for y in range(band.height) for x in range(480)]
        dark = [x for x, (r, g, b) in pixels if r + g + b < 6]
        green = [x for x, (r, g, b) in pixels if g > 240 and r < 12 and b < 12]
        light = [x for x, (r, g, b) in pixels if min(r, g, b) > 250]
        # The ramp runs black, then the 80% green stop, then white.
        assert dark and green and light
        span = max(light) - min(dark)
        assert abs((min(green) - min(dark)) / span - 0.8) < 0.05


def _sheet(size, mode='RGB'):
    out = io.BytesIO()
    Image.new(mode, size, (40, 70, 110)).save(out, 'PNG')
    return out.getvalue()


MANY = [(f'Temperate broadleaf forest {index}', '#%02x%02x%02x' % (index * 8, 90, 40)) for index in range(31)]


def test_a_wide_world_sheet_keeps_its_key_to_a_small_band():
    # The owner (16 October 2026): the key took about 30% of the image.
    keyed = append_key(_sheet((2048, 1024)), {'title': 'Biomes', 'swatches': MANY, 'note': ''})
    with Image.open(io.BytesIO(keyed)) as image:
        assert image.width == 2048
        share = 1 - 1024 / image.height
    assert share <= 0.18, share


def test_a_square_or_tall_sheet_carries_its_key_at_its_side():
    keyed = append_key(_sheet((1600, 1600)), {'title': 'Realms', 'swatches': MANY, 'note': 'Borders in the third age.'})
    with Image.open(io.BytesIO(keyed)) as image:
        assert image.height == 1600 and image.width > 1600
        assert image.crop((0, 0, 1600, 1600)).tobytes() == Image.open(io.BytesIO(_sheet((1600, 1600)))).tobytes()
        share = 1 - 1600 / image.width
    assert share <= 0.2, share


def test_key_type_reads_at_full_size_and_drops_a_caption_the_title_already_says():
    from world.map_key import _caption, type_size
    assert type_size(2048, 1024) >= 15 and type_size(1024, 512) == 12 and type_size(48, 24) == 12
    assert type_size(4096, 2048) > type_size(2048, 1024)
    assert _caption('Annual temperature', {'label': 'Annual mean temperature'}) == ''
    assert _caption('Physical relief', {'label': 'Elevation, sea floor to summit'}) == 'Elevation, sea floor to summit'
    assert _caption('River flow', {'label': 'Flow', 'log': True}) == 'logarithmic'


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
    from world.biomes import BIOMES
    # All classes present, preserving their persisted numeric IDs (Built
    # ground joined as class 31 in 31c4fb1b).
    ids = np.array([list(range(len(BIOMES)))] * 4)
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


def test_the_satellite_look_keys_its_sea_depth_and_ground_not_heights():
    import numpy as np
    from world.map_catalog import relief_scale_for
    elevation = np.array([[-6000.0, -200.0], [300.0, 4000.0]])
    land = elevation > 0
    scale = relief_scale_for(elevation, land, "satellite")
    # The land is painted from what covers it, so no height is keyed.
    assert scale["label"] == "Sea depth, deepest to the shore"
    assert scale["minimum"] == -6000.0 and scale["maximum"] == 0.0
    assert scale["gradient"][0].endswith(" 0.0%") and scale["gradient"][-1].endswith(" 100.0%")
    assert {row["label"] for row in scale["swatches"]} >= {"Forest", "Desert sand", "Snow and ice"}
    # Every other look keys elevation.
    assert relief_scale_for(elevation, land, "natural")["label"] == "Elevation, sea floor to summit"


def test_a_continent_in_the_satellite_look_keys_its_ground_as_the_world_map_does():
    import numpy as np
    from world.continent_views import native_key
    from world.map_catalog import relief_scale_for
    elevation = np.array([[-6000.0, -200.0], [300.0, 4000.0]])
    values = {"land": elevation > 0, "elevation": elevation}
    entries = native_key("relief", None, values, satellite=True)["entries"]
    world = relief_scale_for(elevation, elevation > 0, "satellite")["swatches"]
    # Its seas by depth, then every kind of ground and the lakes, in the
    # World map key's colours: not the water alone.
    assert [label for _colour, label in entries[:2]] == ["Shallow sea", "Deep sea"]
    assert [[row["colour"], row["label"]] for row in world] == entries[2:]
