"""A disc has a hub; a flat sheet has a middle. A battle place says so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _source():
    return (WEB / "campaign-battle.js").read_text(encoding="utf-8")


def test_a_globe_battle_still_asks_for_latitude_and_longitude():
    text = _source()
    assert "Pick the place on the campaign map, choose a token, or type its latitude and longitude." in text
    assert "Latitude runs from -90 to 90." in text
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'data-i18n="Latitude"' in html
    assert 'id="campaign-battle-lat"' in html


def test_a_disc_or_flat_battle_asks_for_the_hub_or_the_middle():
    text = _source()
    assert "shapedPointText" in text or "discKm" in text
    assert "Distance from the hub in km" in text
    assert "Bearing (0–359°)" in text
    assert "East (km)" in text
    assert "North (km)" in text
    assert "type its distance from the hub and bearing" in text
    assert "kilometres east and north of the middle" in text
    assert "Enter a distance from the hub and a bearing." in text
    assert "Enter kilometres east and north of the middle." in text
