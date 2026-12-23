"""A disc has a hub; a flat sheet has a middle. Homeland coordinates say so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _source():
    return (WEB / "nation-brief.js").read_text(encoding="utf-8")


def test_a_globe_homeland_still_names_the_equator():
    text = _source()
    assert "0 is the equator; positive numbers go north, negative numbers go south." in text
    assert "Latitude — north or south" in text
    assert "Homeland latitude" in text


def test_a_disc_or_flat_homeland_names_the_hub_or_the_middle():
    text = _source()
    assert "Distance from the hub in km" in text
    assert "Bearing (0–359°)" in text
    assert "East (km)" in text
    assert "North (km)" in text
    assert "0 is the hub" in text
    assert "0 is the middle" in text
