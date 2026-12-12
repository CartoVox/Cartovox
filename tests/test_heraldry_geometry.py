"""SVG and manuscript PNG share the same shield geometry."""
from world import heraldry as h, heraldry_geometry as g
from world.heraldry_png import _Canvas, subpaths


def test_shield_outlines_are_distinct_and_leave_room_for_a_central_charge():
    canvas = _Canvas(200, 240, 1)
    masks = [canvas.mask(path) for path in g.SHIELDS.values()]
    assert len(set(m.tobytes() for m in masks)) == len(masks) >= 11
    assert all(m[90:150, 70:130].all() and not m[0].any() for m in masks)


def test_partitions_and_ordinaries_have_all_twelve_profiles():
    for kinds, draw in (
        (set(h.DIVISIONS[1:]) | set(g.DIVISIONS), lambda k, l: g.fields({"division": k, "line": l})),
        (set(h.ORDINARIES) | set(g.ORDINARIES), lambda k, l: g.ordinary(k, l, h._shield_path("heater"))),
    ):
        for kind in kinds:
            paths = {" ".join(draw(kind, line)) for line in g.LINES}
            assert len(paths) == 12, kind
            for d in paths:
                assert all(len(points) >= 3 for points in subpaths(d))


def test_repeated_divisions_have_distinct_counts():
    canvas = _Canvas(100, 120, .5)
    for kind, counts in g.COUNTS.items():
        masks = [canvas.mask(g.fields({"division": kind, "count": n})[0]) for n in counts]
        assert len(set(m.tobytes() for m in masks)) == len(counts)
        assert all(.32 < m.mean() < .68 for m in masks)
