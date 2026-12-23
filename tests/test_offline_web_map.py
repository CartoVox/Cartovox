import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from PIL import Image

from studio_routes.world_exports import get_offline_web_map
from world import offline_web_map


def _data(archive):
    script = archive.read("map-data.js").decode()
    return json.loads(script.removeprefix("globalThis.cartovoxMap = ").rstrip().removesuffix(";"))


@pytest.mark.parametrize(("title", "exported"), [("Known coast", "Known coast"),
                                                ("The known world", "Die bekannte Welt")])
def test_player_archive_has_only_visible_places_layers_and_pixels(tmp_path, monkeypatch, title, exported):
    author = "GM-world-name"
    campaign = {"id": "a", "player_title": title, "visible_map_views": ["relief", "realms"],
                "visible_lore_categories": ["capitals", "story_pins"], "revealed_feature_ids": [],
                "fog": {"enabled": True, "steps": [{"kind": "circle", "op": "reveal",
                    "radius_km": 900, "points": [[-1, 0]]}]}}
    overlay = {"features": [
        {"id": "known", "name": "Known port", "category": "capitals", "lon": -1, "lat": 0},
        {"id": "fog", "name": "Fogged town", "category": "capitals", "lon": 5, "lat": 50},
        {"id": "secret", "name": "GM vault", "category": "story_pins", "lon": -1, "lat": 0},
        {"id": "hidden", "name": "GM mountain", "category": "mountains", "lon": -1, "lat": 0},
    ]}
    tile = tmp_path / "original.png"
    Image.new("RGB", (516, 516), (250, 30, 40)).save(tile)
    from world import lore_map

    monkeypatch.setattr(offline_web_map, "MAX_LEVEL", 1)
    monkeypatch.setattr(offline_web_map, "_campaign", lambda _world, _id: campaign)
    monkeypatch.setattr(lore_map, "build_lore_overlay", lambda _world, **_kw: overlay)
    monkeypatch.setattr(offline_web_map.map_tiles, "capability", lambda *_: {"revision": "fixture"})
    calls = []
    monkeypatch.setattr(offline_web_map.map_tiles, "render_place",
                        lambda _world, layers, *place, before=None: calls.append((list(layers), place)) or
                        [tile for _layer in layers])
    (tmp_path / "world_summary.json").write_text(json.dumps({"name": author}))
    (tmp_path / "world_lore.json").write_text(json.dumps({"timeline": [
        {"era": "GM era", "events": [{"event": "GM ambush", "year": "2024"}]}]}))
    assert get_offline_web_map("fixture", str(tmp_path), {"estimate": ["1"], "players": ["1"]}, {}).body["tiles"] == 10
    result = get_offline_web_map("fixture", str(tmp_path), {"players": ["1"], "language": ["de"]}, {})
    assert result.download_name == "player-web-map.zip" and result.remove_after
    try:
        with ZipFile(result.path) as archive:
            data = _data(archive)
            assert data["language"] == "de" and data["ui"]["Search places"] == "Orte suchen"
            assert data["title"] == exported and data["timeline"] == []
            assert [row["name"] for row in data["places"]] == ["Known port"]
            assert all(layers == ["relief"] for layers, _place in calls)
            tiles = [name for name in archive.namelist() if name.startswith("tiles/")]
            assert len(tiles) == 10 and all(name.startswith("tiles/relief/") for name in tiles)
            # A place the party has seen nothing of is black, and never drawn.
            assert sorted(place for _layers, place in calls) == [
                (0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 1, 1), (1, 2, 0), (1, 2, 1)]
            raw = archive.read("map-data.js").decode()
            for private in (author, "Fogged town", "GM vault", "GM mountain", "GM ambush", "historical_map"):
                assert private not in raw
            import io
            tile = Image.open(io.BytesIO(archive.read("tiles/relief/0/0/0.png")))
            assert tile.getpixel((0, 0)) == (11, 12, 15)
            assert tile.getpixel((509, 256)) == (250, 30, 40)
            unseen = Image.open(io.BytesIO(archive.read("tiles/relief/1/0/0.png")))
            assert unseen.size == (512, 512) and unseen.getcolors() == [(512 * 512, (11, 12, 15))]
    finally:
        Path(result.path).unlink()


def test_offline_map_controls_and_legends_have_translations_in_every_language():
    texts = {*offline_web_map.UI_TEXT, "The known world"}
    for title, legend in offline_web_map.LAYERS.values():
        texts.update((title, legend))
    assets = offline_web_map.WebAssets.default()
    for language in ("de", "fr", "es", "pt", "pl"):
        messages = json.loads(assets.read(f"locales/{language}.json")[0])["messages"]
        assert not texts.difference(messages), language
