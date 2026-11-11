"""World-map places are sized from the ground that feeds them."""
import numpy as np

from world.settlement_population import BOUNDS, assign, rank_size
from world.sphere import Grid


def _rec(row, col, **extra):
    return {"row": row, "col": col, "harbour": 0.0, "port": False, **extra}


def test_people_follow_farmland_market_and_tier():
    grid = Grid(72, 36, 6371.0)
    land = np.zeros((36, 72), bool)
    land[10:26, 10:60] = True
    suit = np.where(land, 0.2, 0.0)
    suit[12:20, 12:24] = 0.9          # a rich plain round the capital
    capitals = [_rec(15, 16)]
    regional = [_rec(15, 40)]
    towns = [_rec(22, 18), _rec(22, 50), _rec(14, 56, port=True, harbour=0.5)]
    reading = assign(grid, suit, land, np.zeros_like(land), (capitals, regional, towns))
    everyone = capitals + regional + towns
    people = [rec["population"] for rec in everyone]
    assert all(rec["hinterland_people"] > 0 for rec in everyone)
    assert people[0] > people[1] > max(people[2:])
    for rec, tier in zip(everyone, ["capital", "regional"] + ["town"] * 3):
        low, high = BOUNDS[tier]
        assert low <= rec["population"] <= high
    assert reading["places"] == 5 and reading["slope"] < 0


def test_a_place_with_no_farmland_keeps_its_tier_floor():
    grid = Grid(36, 18, 6371.0)
    land = np.zeros((18, 36), bool)
    land[9, 9] = True
    towns = [_rec(9, 9)]
    assign(grid, np.zeros((18, 36)), land, np.zeros_like(land), ([], [], towns))
    assert towns[0]["population"] == BOUNDS["town"][0]
    assert towns[0]["hinterland_people"] == 0


def test_rank_size_reads_zipf():
    reading = rank_size([100000 // rank for rank in range(1, 50)])
    assert abs(reading["slope"] + 1.0) < 0.05 and reading["r2"] > 0.99
    assert rank_size([5, 3])["slope"] is None
