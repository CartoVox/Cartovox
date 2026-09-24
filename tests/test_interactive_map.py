"""The world map as one offline page whose places can be clicked."""

from __future__ import annotations

import json
import re

import pytest
from PIL import Image

from world import interactive_map


def _world(tmp_path, monkeypatch, entries, *, scaled=False):
    folder = tmp_path / "projection_sources"
    folder.mkdir()
    Image.new("RGB", (360, 180), "tan").save(folder / "01_relief.png")
    if scaled:
        Image.new("RGB", (720, 360), "tan").save(folder / "01_relief@2x.png")
    monkeypatch.setattr(interactive_map.gz, "build_gazetteer_index",
                        lambda _dir: {"world": "Dulbar", "entries": entries})
    return tmp_path


def _entry(ident, kind, name, lat=10.0, lon=20.0, **extra):
    return dict(id=ident, kind=kind, kind_label=kind.title(), name=name,
                subtitle="a place", lat=lat, lon=lon, **extra)


def _data(page):
    raw = re.search(r'<script id="places" type="application/json">(.*?)</script>',
                    page, re.S).group(1)
    return json.loads(raw.replace("<\\/", "</"))


def test_places_are_grouped_and_areas_without_a_position_are_left_out(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [
        _entry("cities:C1", "cities", "Anchor"), _entry("cities:s2", "cities", "Brine"),
        _entry("cities:t9", "cities", "Cove"), _entry("ranges:R1", "ranges", "The Spine"),
        _entry("lands:N1", "lands", "A natural region"),
        _entry("realms:C1", "realms", "Nowhere", lat=None, lon=None)])
    result = interactive_map.build(str(world))
    data = _data(result["html"])
    assert [(row["name"], row["group"]) for row in data["places"]] == [
        ("Anchor", "capital"), ("Brine", "seat"), ("Cove", "town"), ("The Spine", "ranges")]
    groups = {row["id"]: row for row in data["groups"]}
    assert groups["capital"]["open"] and not groups["town"]["open"]
    assert result["places"] == 4


def test_a_name_cannot_become_markup(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [
        _entry("cities:C1", "cities", "</script><script>alert(1)</script>")])
    page = interactive_map.build(str(world))["html"]
    assert page.count("</script>") == 2
    assert _data(page)["places"][0]["name"] == "</script><script>alert(1)</script>"
    assert "innerHTML" not in page


def test_the_page_makes_no_request_of_its_own(tmp_path, monkeypatch):
    page = interactive_map.build(str(_world(tmp_path, monkeypatch, [])))["html"]
    assert not re.search(r'(src|href)="(https?:)?//', page)
    assert "fetch(" not in page and "XMLHttpRequest" not in page
    assert 'src="data:image/jpeg;base64,' in page


def test_the_sharpest_saved_copy_is_embedded(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [], scaled=True)
    result = interactive_map.build(str(world))
    assert result["source"] == "projection_sources/01_relief@2x.png"
    assert result["size"] == [720, 360]


def test_an_unknown_map_or_a_missing_sheet_is_refused(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [])
    with pytest.raises(ValueError):
        interactive_map.build(str(world), "political")
    with pytest.raises(FileNotFoundError):
        interactive_map.build(str(world), "biomes")
