"""A disc has a hub; a flat sheet has a middle. Basin pits say so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def test_a_globe_basin_pit_still_names_degrees():
    text = (WEB / "world-dashboard.js").read_text(encoding="utf-8")
    start = text.index("const pitLabel")
    block = text[start:text.index("const status", start)]
    assert "shapedPointText" in block
    assert "${value(lat)}°, ${value(lon)}°" in block


def test_a_disc_or_flat_basin_pit_uses_the_worlds_own_place_words():
    text = (WEB / "world-dashboard.js").read_text(encoding="utf-8")
    start = text.index("const pitLabel")
    block = text[start:text.index("const status", start)]
    assert "AtlasMapGeometry?.shapedPointText" in block
