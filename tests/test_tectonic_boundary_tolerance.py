"""Boundary-lines plate maps forgive what a drawing picks up on its way in
(world/tectonic_guide.py): a tester's black-on-white map was refused for
two loose ends nobody could see. Each forgiveness has its own case; what
is still refused says where, rings it on a picture and offers Painted
lines, which now finds black lines by itself."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import import_workshop as iw
from world import tectonic_guide as tg

TESTER = Path(__file__).parent / 'fixtures' / 'tectonic' / 'tester-plate-lines.png'
SHEET = {'field': np.zeros((180, 360))}


def encode(image, kind='PNG', **settings):
    stream = io.BytesIO()
    image.save(stream, format=kind, **settings)
    return stream.getvalue()


def network(width=800, height=400, pen=3):
    """Three plates: a line round the world, and two meridians above it
    from the north pole down to it."""
    image = Image.new('L', (width, height), 255)
    draw = ImageDraw.Draw(image)
    draw.line([(0, height // 2), (width, height // 2)], fill=0, width=pen)
    for x in (width // 4, 3 * width // 4):
        draw.line([(x, 0), (x, height // 2)], fill=0, width=pen)
    return image, draw


def plates(data, **options):
    return tg.read(data, 'plates.png', SHEET, **options)


def same_plates(a, b):
    """The share of cells on which two readings agree, plates matched by
    overlap; 1.0 when they are the same plates under other numbers."""
    pairs = {}
    for plate in np.unique(a):
        pairs[plate] = np.bincount(b[a == plate]).argmax()
    assert len(set(pairs.values())) == len(pairs), 'two plates read as one'
    return float(np.mean(np.vectorize(pairs.get)(a) == b))


def test_the_testers_map_reads_as_the_same_eleven_plates_in_both_formats():
    data = TESTER.read_bytes()
    lines = plates(data)
    assert lines['report']['plate_count'] == 11
    notes = ' '.join(lines['report']['notes'])
    assert 'specks or small marks' in notes and 'joined the plate beside it' in notes
    detected = plates(data, format='painted-lines')
    painted = detected['report']['painted']
    assert detected['report']['plate_count'] == 11
    assert painted['colour_source'] == 'detected' and painted['line_colour'] == '#000000'
    chosen = plates(data, format='painted-lines', options={'line_colour': '#000000'})
    np.testing.assert_array_equal(chosen['plate_id'], detected['plate_id'])
    assert same_plates(lines['plate_id'], detected['plate_id']) > .99


def test_a_clean_network_reads_with_nothing_forgiven():
    image, _draw = network()
    result = plates(encode(image))
    assert result['report']['plate_count'] == 3
    assert result['report']['notes'] == [
        'Fitted to the main map and given the same geometric edits; longitude wraps.']


def test_a_short_gap_is_bridged_and_a_wide_one_is_ringed():
    clean, _ = network()
    expected = plates(encode(clean))['plate_id']
    for gap, reads in ((5, True), (40, False)):
        image, draw = network()
        draw.rectangle((195, 200 - gap - 2, 205, 198), fill=255)  # the left meridian stops short
        if reads:
            result = plates(encode(image))
            assert result['report']['plate_count'] == 3
            assert any('1 gap of up to 1% of the width was bridged' in note for note in result['report']['notes'])
            assert same_plates(result['plate_id'], expected) > .99
            continue
        with pytest.raises(tg.LooseEnds) as refused:
            plates(encode(image))
        error = refused.value
        assert 'open ends: 1 line end closes nothing' in str(error) and 'Painted lines' in str(error)
        (row, column), = error.loose
        assert abs(column - 200 / 800) < .01 and abs(row - (200 - gap - 2) / 400) < .02
        assert error.preview.startswith('data:image/png;base64,')


def test_a_spur_past_a_junction_is_let_be():
    image, draw = network()
    draw.line([(200, 200), (200, 204)], fill=0, width=1)  # overshoots the line it meets
    result = plates(encode(image))
    assert result['report']['plate_count'] == 3


def test_a_line_that_stops_at_the_side_edge_with_nothing_across_divides_nothing_there():
    image, draw = network()
    draw.line([(600, 100), (800, 100)], fill=0, width=3)  # runs off the right edge only
    result = plates(encode(image))
    assert result['report']['plate_count'] == 3
    assert any('1 line stops at the left or right edge' in note for note in result['report']['notes'])


@pytest.mark.parametrize('offset', [0, 3])
def test_a_line_that_carries_on_across_the_seam_still_wraps(offset):
    image, draw = network()
    draw.line([(600, 100), (800, 100)], fill=0, width=3)
    draw.line([(0, 100 + offset), (200, 100 + offset)], fill=0, width=3)
    result = plates(encode(image))
    ids = result['plate_id']
    assert result['report']['plate_count'] == 4
    # One plate reaches across the seam from the right edge to the left.
    np.testing.assert_array_equal(ids[60, 0], ids[60, -1])
    assert ids[60, 0] != ids[150, 0]


def test_specks_dots_and_lettering_are_left_out_and_counted():
    clean, _ = network()
    expected = plates(encode(clean))['plate_id']
    image, draw = network()
    draw.point((100, 300), fill=0)                  # a one-pixel dot inside a plate
    draw.rectangle((500, 320, 502, 322), fill=0)    # a small speck
    draw.text((420, 60), 'Pacific', fill=0)         # a label
    result = plates(encode(image))
    np.testing.assert_array_equal(result['plate_id'], expected)
    note = next(note for note in result['report']['notes'] if 'specks or small marks' in note)
    assert int(note.split()[0]) >= 3


def test_antialiased_and_jpeg_lines_read_as_the_clean_drawing():
    clean, _ = network()
    expected = plates(encode(clean))['plate_id']
    big, _ = network(1600, 800, pen=5)
    soft = big.resize((800, 400), Image.Resampling.LANCZOS)
    for data in (encode(soft), encode(soft.convert('RGB'), 'JPEG', quality=70)):
        result = plates(data)
        assert result['report']['plate_count'] == 3
        assert same_plates(result['plate_id'], expected) > .98


def test_a_region_under_one_percent_joins_the_plate_beside_it():
    image, draw = network()
    draw.ellipse((380, 260, 410, 290), outline=0, width=2)  # 0.3% of the sheet
    result = plates(encode(image))
    assert result['report']['plate_count'] == 3
    assert any('1 region under 1% of the sheet' in note for note in result['report']['notes'])


def test_grey_shading_and_coloured_annotations_are_still_refused():
    image, _ = network()
    shaded = np.asarray(image).copy()
    shaded[250:350, 100:700] = 170  # a grey fill, not an edge of a line
    with pytest.raises(ValueError, match='plain white background'):
        plates(encode(Image.fromarray(shaded)))
    coloured = image.convert('RGB')
    ImageDraw.Draw(coloured).rectangle((100, 250, 300, 300), fill=(220, 30, 30))
    with pytest.raises(ValueError, match='coloured annotations'):
        plates(encode(coloured))


def test_the_import_page_gets_the_ringed_picture_with_the_refusal():
    yy, xx = np.mgrid[:48, :96]
    land = ((xx - 48) / 32) ** 2 + ((yy - 24) / 18) ** 2 < 1
    main = encode(Image.fromarray(np.where(land, 255, 0).astype(np.uint8)))
    image = Image.new('L', (96, 48), 255)
    ImageDraw.Draw(image).line((20, 20, 60, 20), fill=0, width=2)
    guides = {'tectonic': {'data': encode(image), 'filename': 'open.png', 'format': 'boundary-lines'}}
    review = iw.inspect(main, 'coast.png', kind='land-water', guides=guides)
    assert 'open ends: 2 line ends close nothing' in review['guides']['errors']['tectonic']
    assert review['guides']['error_previews']['tectonic'].startswith('data:image/png;base64,')
