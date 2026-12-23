"""A disc has a hub and a rim. Its grid tips say so, not latitude."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def test_a_globe_grid_tip_still_names_latitude():
    extras = (WEB / "map-extras.js").read_text(encoding="utf-8")
    grid = (WEB / "continent-grid.js").read_text(encoding="utf-8")
    assert "Squares are degrees of latitude and longitude" in extras
    assert "Squares are degrees of latitude and longitude, finer than a degree" in grid
    assert "Mark the tropics and polar circles, or lines of latitude and longitude" in extras


def test_a_disc_grid_tip_names_the_hub_not_latitude():
    grid = (WEB / "continent-grid.js").read_text(encoding="utf-8")
    extras = (WEB / "map-extras.js").read_text(encoding="utf-8")
    tip_at = grid.index("nodes.size.dataset.tip")
    tip = grid[tip_at:tip_at + 450]
    assert "disc()" in tip
    disc_line = next(line for line in tip.splitlines() if "disc()" in line)
    assert "hub" in disc_line.lower()
    assert "latitude" not in disc_line.lower()
    assert "Grid spacing on the disc, measured from the hub." in disc_line
    ring_at = extras.index("function syncRing")
    ring = extras[ring_at:extras.index("function title", ring_at)]
    disc_branch = ring.split("if (rings)", 1)[1].split("} else {", 1)[0]
    assert "hub" in disc_branch.lower()
    assert "latitude" not in disc_branch.lower()
    assert "polar" not in disc_branch.lower()
    assert "Mark rings at a distance from the hub" in disc_branch
