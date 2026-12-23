"""A disc has a hub; a flat sheet has a middle. Imported place words say so."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _source():
    return (WEB / "lore-import.js").read_text(encoding="utf-8")


def test_a_globe_import_still_names_latitude_and_longitude():
    text = _source()
    assert "Source place coordinates: {latitude}° latitude, {longitude}° longitude." in text
    assert "Copy source latitude {latitude}, longitude {longitude}" in text
    assert "Place location to import: {latitude}° latitude, {longitude}° longitude." in text


def test_a_disc_or_flat_import_names_the_place_not_latitude():
    text = _source()
    assert "shapedPointText" in text
    assert "Source place: {place}." in text
    assert "Copy source place {place}" in text
    assert "Place location to import: {place}." in text
