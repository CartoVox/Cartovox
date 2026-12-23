"""A disc has a hub; a flat sheet has a middle. Reference calibration says so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _source():
    return (WEB / "render-objects.js").read_text(encoding="utf-8")


def test_a_globe_reference_still_asks_for_latitude_and_longitude():
    text = _source()
    assert "{number}: {lat}° latitude, {lon}° longitude" in text
    assert "Enter latitude from −90 to 90 and longitude from −180 to 180." in text
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "Destination latitude" in html
    assert "Destination longitude" in html


def test_a_disc_or_flat_reference_names_the_hub_or_the_middle():
    text = _source()
    assert "shapedPointText" in text
    assert "{number}: {place}" in text
    assert "Distance from the hub in km" in text
    assert "Bearing (0–359°)" in text
    assert "East (km)" in text
    assert "North (km)" in text
    assert "Enter a distance from the hub and a bearing." in text
    assert "Enter kilometres east and north of the middle." in text
