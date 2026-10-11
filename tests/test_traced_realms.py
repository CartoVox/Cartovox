"""Traced realms come back as traced (tester round 2026-09-23).

"I traced 5 realms, put it in for 5 hearths with no minor hearths and no
minor realms ... and it still never works out", with screenshots of blocky
rectangles hanging off the drawn borders.

Measured on a five-strip drawing: a realm traced without a capital was
founded anywhere in a 2,200 km circle round its middle, so two strips chose
the same cell in the first one. The duplicate was dropped, an invented
hearth took its place, and the second strip went 29% to its neighbour and
53% to wilderness. Outside the borders the realm flood ran on in four-cell
blocks.
"""
from __future__ import annotations

import numpy as np

from world.drawn_rivers import roster_from_drawing, polygon_mask
from world.nation_brief import Ground, anchors, normalise
from world.settlement import confine_drawn_realms, smooth_frontiers
from world.sphere import Grid

W, H = 144, 72


def strip(x0, x1, y0=40.0, y1=-40.0):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def ground(suitability=None):
    grid = Grid(W, H, 6100.0)
    land = np.zeros((H, W), bool)
    land[16:56, 20:124] = True
    if suitability is None:
        suitability = np.zeros((H, W))
        # The best ground on the whole continent sits in the first strip.
        suitability[30:40, 20:60] = np.linspace(1.0, 0.2, 40)[None, :]
        suitability[land & (suitability == 0)] = 0.1
    return Ground(grid, land, suitability=suitability, coast_km=np.ones((H, W)))


def test_every_traced_realm_is_founded_inside_its_own_border():
    drawn = [{"name": f"R{i}", "points": strip(-130 + 40 * i, -90 + 40 * i)}
             for i in range(5)]
    brief = normalise({"realms": roster_from_drawing(drawn, [])})
    assert all(realm["border"] for realm in brief["realms"])
    site_ground = ground()
    placed = anchors(brief, site_ground)
    assert len(placed) == 5
    assert len({anchor["index"] for anchor in placed}) == 5
    for realm, anchor in zip(drawn, placed):
        mask = polygon_mask(realm["points"], W, H)
        assert mask[anchor["row"], anchor["column"]], (
            f"{realm['name']} was founded outside its own border")


def test_no_two_realms_share_a_founding_cell_even_without_borders():
    """A brief written by hand has circles, not borders; they overlap."""
    brief = normalise({"realms": [
        {"name": "North", "homeland": {"lat": 0, "lon": -60, "radius_km": 3000}},
        {"name": "South", "homeland": {"lat": 0, "lon": -50, "radius_km": 3000}},
    ]})
    placed = anchors(brief, ground())
    assert len({anchor["index"] for anchor in placed}) == 2


def test_anchors_keep_the_briefs_order():
    brief = normalise({"realms": [
        {"name": "Loose", "homeland": {"lat": 0, "lon": -60, "radius_km": 3000}},
        {"name": "Pinned", "homeland": {"lat": 5, "lon": -100, "radius_km": 600,
                                        "pinned": True}},
    ]})
    assert [a["realm"] for a in anchors(brief, ground())] == ["Loose", "Pinned"]


def test_a_traced_realm_stops_at_its_border_but_keeps_a_sloppy_coast():
    grid = Grid(W, H, 6100.0)
    land = np.zeros((H, W), bool)
    land[20:50, 20:120] = True
    claims = np.full((H, W), -1, np.int16)
    claims[18:52, 18:60] = 0            # traced a little past the coast...
    claims[18:52, 60:98] = 1            # ...and this one stops short of it
    realm = np.full((H, W), -1, np.int16)
    realm[20:50, 20:110] = 1            # the flood ran on from seat 1
    realm[20:50, 110:120] = 2           # a realm nobody drew
    out = confine_drawn_realms(grid, realm, claims, land)
    assert (out[20:50, 20:60] == 0).all()
    assert (out[20:50, 60:98] == 1).all()
    assert (out[20:50, 98:100] == 1).all(), "a sliver past the line stays"
    assert (out[20:50, 104:110] == -1).all(), "the flood past the snap is dropped"
    assert (out[20:50, 110:120] == 2).all(), "an undrawn realm keeps its land"


def test_smoothing_rounds_a_staircase_without_eroding_coasts_or_small_realms():
    land = np.zeros((64, 128), bool)
    land[8:56, 8:120] = True
    land[30:32, 120:126] = True          # a thin peninsula off realm 1
    rows, cols = np.mgrid[0:64, 0:128]
    # A diagonal frontier drawn in 4-cell blocks, as the coarse flood makes it.
    realm = np.where((rows // 4) > (cols // 4) - 8, 0, 1).astype(np.int16)
    realm[30:32, 120:126] = 1
    realm[40:44, 100:104] = 2            # one coarse cell of a small realm
    realm = np.where(land, realm, -1).astype(np.int16)

    def plateaus(a):
        """Rows whose frontier sits in the same column as the row above:
        three in four on a staircase of 4-cell steps, few on a slope."""
        edge = [int(np.argmax(a[row, 8:120] == 1)) for row in range(12, 52)]
        return sum(1 for up, down in zip(edge, edge[1:]) if up == down)

    out = smooth_frontiers(realm, land, 4)
    assert plateaus(realm) >= 25
    assert plateaus(out) <= plateaus(realm) // 2
    assert (out[~land] == -1).all()
    assert (out[30:32, 120:126] == 1).all(), "water does not vote"
    assert (out == 2).sum() >= 8
