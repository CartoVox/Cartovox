"""A disc has a hub; a flat sheet has a middle. Sculpt bounds and flashes say so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _source():
    return (WEB / "editor.js").read_text(encoding="utf-8")


def test_a_globe_sculpt_review_still_names_latitude_and_poles():
    text = _source()
    assert "Bounds {south}° to {north}° latitude and {west}° to {east}° longitude." in text
    assert "Mirroring each stroke across the equator" in text
    assert "A filled polygon cannot go all the way round a pole" in text
    assert "It now covers a pole" in text


def test_a_disc_or_flat_sculpt_uses_the_worlds_own_place_words():
    text = _source()
    assert "shapedPointText" in text
    assert "Bounds from {from} to {to}." in text
    assert "Mirroring each stroke across the middle" in text
    assert "Mirroring each stroke across a line through the hub" in text
    assert "A filled polygon cannot go all the way round the hub" in text
    assert "A filled polygon cannot go all the way round the sheet" in text
    assert "It now covers the hub" in text
    assert "It now covers an edge of the sheet" in text
    assert "Added pending {label} at {place}" in text
    assert "Across the middle" in text
    assert "Across a line through the hub" in text
