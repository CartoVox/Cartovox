"""The server's Rooms and furnishings kit draws what the browser's kit draws."""
import math

import pytest
from test_map_structures import run
from world import interior_kit as kit


def test_every_piece_matches_the_browser_kit_part_for_part(tmp_path):
    entries = run(tmp_path, """
      process.stdout.write(JSON.stringify(api.starterKit(catalog,'clay','interiors')));
    """)
    assert sorted(entry['id'] for entry in entries) == sorted(kit.NAMES)
    for entry in entries:
        assert entry['name'] == kit.NAMES[entry['id']]
        browser = entry['structure']['objects']
        server = kit._parts(entry['id'])
        assert len(browser) == len(server), entry['id']
        for ours, theirs in zip(server, browser):
            assert ours['kind'] == theirs['kind'] and ours['name'] == theirs['name']
            assert theirs['x'] == pytest.approx(50 + ours['x'] / 10)
            assert theirs['y'] == pytest.approx(50 + ours['y'] / 10)
            assert theirs['size'] == pytest.approx(ours['h'] / 10)
            assert theirs['aspect'] == pytest.approx(ours['w'] / ours['h'])
            assert theirs['angle'] == pytest.approx(ours.get('angle', 0))
            for key in ('fill', 'stroke', 'width'):
                assert theirs[key] == ours[key], (entry['id'], ours['name'], key)
            assert theirs['points'] == ours.get('points', []), (entry['id'], ours['name'])


def test_a_placed_piece_keeps_its_shape_at_any_turn():
    serial = iter(range(10000))
    for turn in (0, 90, 33):
        items = kit.objects('bed', lambda x, y: (500 + x * .5, 500 + y * .5), .5, turn, 'g', 'base', 1000,
                            lambda: f'id-{next(serial)}')
        frame = next(item for item in items if item['name'] == 'Bed frame')
        headboard = next(item for item in items if item['name'] == 'Bed headboard')
        # The headboard is 95 kit units behind the frame's middle, at any turn.
        dx, dy = (headboard['x'] - frame['x']) * 10, (headboard['y'] - frame['y']) * 10
        assert math.hypot(dx, dy) == pytest.approx(95 * .5, abs=1e-3)
        assert math.degrees(math.atan2(dx, -dy)) == pytest.approx(turn, abs=1e-3)
        assert frame['angle'] == pytest.approx(turn) and frame['group_names'] == ['Linen bed']


def test_footprints_come_from_what_is_drawn():
    # A hearth's side stones are thin boards drawn as outlines: the footprint
    # is the apron and back stone, not the boards' square frames.
    assert kit.reach('hearth') == (170, 170)
    assert kit.reach('bed') == (145, 217.5)
