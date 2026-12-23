"""A disc has a hub; a flat sheet has a middle. Rebuild drafts say so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _source():
    return (WEB / "rebuild-drafts.js").read_text(encoding="utf-8")


def test_a_globe_rebuild_draft_still_names_latitude_and_longitude():
    text = _source()
    assert "uiText('Latitude')" in text
    assert "uiText('Longitude')" in text
    assert "North at top · Longitude −180° to +180° · Click a place to read it" in text
    assert "Cell {col}, {row} · {lat}° {ns}, {lon}° {ew}" in text


def test_a_disc_rebuild_draft_names_the_hub_not_latitude():
    text = _source()
    assert "continuity?.disc" in text
    assert "Distance from the hub in km" in text
    assert "Bearing (0–359°)" in text
    assert "The disc" in text
    assert "Cell {col}, {row} · {place}" in text
