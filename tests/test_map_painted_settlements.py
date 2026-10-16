"""Painted settlements: every kind of saved place has its own painted stamp,
sized by rank, chosen by the place's id, standing in a clearing, and its
name is set beside it rather than over it."""
import numpy as np
import pytest

from world import cartography as cart, map_illustration as ill, map_painted_stamps as mps
from world import map_painting as painting, render_studio as rs
from test_render_studio import world  # noqa: F401  (fixture)


@pytest.mark.parametrize("rank,port,character,seat,tier,expected", [
    (0, False, "rain-fed agrarian heartland", False, 2, "capital"),
    (0, True, mps.HIGHLAND, True, 0, "capital"),
    (1, False, "rain-fed agrarian heartland", False, 2, "open_city"),
    (1, False, "rain-fed agrarian heartland", True, 2, "city"),
    (1, False, mps.FRONTIER, False, 2, "city"),
    (1, False, mps.HIGHLAND, False, 2, "castle"),
    (1, True, "maritime / archipelagic", False, 2, "port"),
    (2, True, "maritime / archipelagic", False, 0, "port"),
    (2, False, mps.HIGHLAND, False, 2, "castle"),
    (2, False, mps.HIGHLAND, False, 1, "village"),
    (2, False, "river-valley irrigation", False, 0, "hamlet"),
    (2, False, "river-valley irrigation", False, 1, "village"),
    (2, False, "river-valley irrigation", False, 2, "town"),
])
def test_each_settlement_type_maps_to_a_painted_stamp(rank, port, character, seat, tier, expected):
    kind, radii = mps.settlement_stamp(rank, port, character, seat, tier)
    assert kind == expected and kind in mps.PLACE_KINDS
    assert radii >= mps.SETTLEMENT_WIDTHS[kind]


def test_every_settlement_stamp_is_drawn_and_ranked_by_size():
    art = mps.PaintedStamps(5)
    for kind in mps.SETTLEMENT_WIDTHS:
        for variant in range(mps.VARIANTS):
            image, ax, ay = art.place(kind, variant, 48, False)
            alpha = np.asarray(image)[..., 3]
            assert alpha.max() == 255 and 0 < ax < image.width and 0 < ay <= image.height
    widths = mps.SETTLEMENT_WIDTHS
    assert widths["hamlet"] < widths["village"] < widths["town"] < widths["open_city"] < widths["capital"]
    assert widths["town"] < widths["city"] < widths["capital"]
    # A few drawings per kind, and they differ.
    drawings = {np.asarray(art.place("town", v, 48, False)[0]).tobytes() for v in range(mps.VARIANTS)}
    assert len(drawings) == mps.VARIANTS


def test_town_tiers_split_by_share_of_less_suitable_towns():
    assert [mps.town_tier(share) for share in (0.0, 0.39, 0.4, 0.74, 0.75, 1.0)] == [0, 0, 1, 1, 2, 2]


def test_every_settlement_stamp_can_be_painted_by_hand():
    assert set(mps.PLACE_KINDS) <= set(painting.PAINTED_STAMPS)
    assert set(painting.PLACE_STAMPS) == set(mps.PLACE_KINDS)
    sheet = painting.stamp_sheet(stamp_style="painted")
    assert all(len(sheet["sprites"][kind]) == 4 for kind in mps.PLACE_KINDS)


def test_an_authored_city_stroke_still_draws_the_walled_city(monkeypatch):
    """Strokes painted with "city" have always drawn a walled city; they
    still do, and the unwalled city is a stamp of its own."""
    walls = []
    original = mps.PaintedStamps._wall
    def wall(self, canvas, *args):
        walls.append(1)
        return original(self, canvas, *args)
    monkeypatch.setattr(mps.PaintedStamps, "_wall", wall)
    art = mps.PaintedStamps(painting.STAMP_SEED)
    drawn = {}
    for kind in ("city", "open_city"):
        walls.clear()
        stroke = {"id": kind, "layer": "base", "tool": "stamp", "points": [[50, 50, 1]], "size": 3, "opacity": 1,
                  "pressure": "none", "stamp": kind, "seed": 1, "spacing": 1, "jitter": 0, "scale_jitter": 0, "snow": 0}
        (instance,) = painting.scatter(painting.clean([stroke])[0], .5)
        sprite, _, _ = painting.stamp_sprite(art, instance, 1000, painted=art)
        assert np.asarray(sprite)[..., 3].any()
        drawn[kind] = bool(walls)
    assert drawn == {"city": True, "open_city": False}


def _plan(world_dir, style="painted", layers=("forests", "mountains", "settlements", "labels")):
    return rs.plan(world_dir, resolution=1024, layers=list(layers),
                   appearance={"stamp_style": style, "map_style": "illustrated"})


def test_painted_places_are_laid_out_once_by_id_without_overlapping(world):  # noqa: F811
    source = rs.Source(world)
    plan = _plan(world)
    stamps = cart.painted_settlement_stamps(source, plan, {})
    assert stamps and {stamp["kind"] for stamp in stamps} >= {"capital"}
    capital = [stamp for stamp in stamps if stamp["id"].startswith("C")]
    towns = [stamp for stamp in stamps if stamp["id"].startswith("t")]
    assert capital and towns and min(s["width"] for s in capital) > max(s["width"] for s in towns)
    for first in stamps:
        for second in stamps:
            if first is second:
                continue
            a, b = first["box"], second["box"]
            assert not (a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1])
    # The drawing follows the place's id, not where it stands.
    import zlib
    assert all(stamp["variant"] == zlib.crc32(stamp["id"].encode()) % mps.VARIANTS for stamp in stamps)


def test_trees_clear_from_painted_towns_only(world):  # noqa: F811
    source = rs.Source(world)
    painted = ill.tree_placements(source, _plan(world), {})
    unsettled = ill.tree_placements(source, _plan(world, layers=("forests", "mountains")), {})
    drawn = ill.tree_placements(source, _plan(world, "drawn"), {})
    drawn_unsettled = ill.tree_placements(source, _plan(world, "drawn", ("forests", "mountains")), {})
    assert all(np.array_equal(drawn[key], drawn_unsettled[key]) for key in drawn)
    assert len(painted["x"]) < len(unsettled["x"])
    for stamp in cart.painted_settlement_stamps(source, _plan(world), {}):
        x0, y0, x1, y1 = stamp["box"]
        inside = (painted["x"] > x0) & (painted["x"] < x1) & (painted["y"] > y0) & (painted["y"] < y1)
        assert not inside.any()


def test_labels_stand_beside_their_painted_place(world):  # noqa: F811
    source = rs.Source(world)
    plan = _plan(world)
    cache = {}
    marks = cart.painted_label_marks(source, plan, cache)
    assert marks and cart.painted_label_marks(source, _plan(world, "drawn"), {}) is None
    records, _, _ = cart.label_context(source, plan["appearance"], 1024)
    common = dict(columns=source.columns, rows=source.rows, sheet_width=1024, sheet_height=512)
    placed, _ = rs.place_labels(records, {}, marks=marks, **common)
    boxes = {stamp["id"]: stamp["box"] for stamp in cart.painted_settlement_stamps(source, plan, cache)}
    assert placed
    for label in placed:
        for box in boxes.values():
            left, top, right, bottom = label["box"]
            assert not (left < box[2] - 1 and right > box[0] + 1 and top < box[3] - 1 and bottom > box[1] + 1)
    # Without marks the layout is the plain one, unchanged.
    assert rs.place_labels(records, {}, **common) == rs.place_labels(records, {}, marks=None, **common)
