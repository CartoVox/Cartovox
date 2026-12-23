"""A disc has a hub; a flat sheet has a middle. Sky exact position says so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def test_a_globe_sky_still_names_latitude_and_longitude():
    text = (WEB / "sky-observatory.js").read_text(encoding="utf-8")
    assert "data?.flat_sheet?'North (km)':'Latitude'" in text
    assert "data?.flat_sheet?'East (km)':'Longitude'" in text


def test_a_flat_sky_does_not_keep_latitude_captions():
    text = (WEB / "sky-observatory.js").read_text(encoding="utf-8")
    start = text.index("function translate")
    block = text[start:text.index("function drawStars", start)]
    assert "flat_sheet" in block
    assert "North (km)" in block
    assert "East (km)" in block
    readout = text[text.index("function observerText"):text.index("function discSays")]
    assert "sheetMiddleText" in readout
