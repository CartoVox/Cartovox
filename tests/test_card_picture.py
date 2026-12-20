"""One Library picture for every kind of world (world/card_picture.py).

Owner, 27 Nov 2026: the cards changed with the map look last chosen, and
globes, discs, regions and flat worlds each wore a different style. The card
picture is drawn from the saved world alone in natural colour, fills the
card's 2:1 frame edge to edge (a disc whole and round on a blurred backdrop
of itself), and is kept until the world itself changes.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import card_picture as cp


def _fields(rows: int, cols: int) -> dict:
    from world.biomes import BIOME_INDEX
    y, x = np.mgrid[0:rows, 0:cols]
    elevation = (1800.0 - 90.0 * np.hypot(x - cols / 2, y - rows / 2) ** 1.1).astype(np.float32)
    land = elevation > 0
    biome = np.where(land, BIOME_INDEX["temperate_forest"] if "temperate_forest" in BIOME_INDEX
                     else 1, 0).astype(np.int16)
    river = np.zeros((rows, cols), bool)
    river[rows // 2, cols // 2:cols // 2 + 4] = True
    return {"elevation": elevation, "land": land, "biome_id": biome,
            "lake": np.zeros((rows, cols), bool), "is_river": river}


def _globe(folder: Path, rows=30, cols=60) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "world.json").write_text(json.dumps({"name": "Globe"}))
    (folder / "world_config.json").write_text(json.dumps({"radius_km": 6371}))
    np.savez_compressed(folder / "world_data.npz", **_fields(rows, cols))
    return folder


def _flat(folder: Path, rows=40, cols=50) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "flat_world.json").write_text(json.dumps({"grid": {"width": cols, "height": rows}}))
    (folder / "world_config.json").write_text(json.dumps({"flat_edge": "sea"}))
    np.savez_compressed(folder / "world_data.npz", **_fields(rows, cols),
                        flat_inside=np.ones((rows, cols), bool))
    return folder


GREEN = (82, 117, 63)


def _region(folder: Path, *, disc: bool, size=(120, 80)) -> Path:
    """A region (or disc) world whose region tiles are not built: its
    picture is drawn from the card picture it carries."""
    from world.region_worlds import card_paths
    rid = "r1234567890"
    record = {"region": rid, "level": "standard"}
    if disc:
        record["disc"] = {"rim_deg": 40.0, "diameter_km": 4000}
        size = (100, 100)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "world.json").write_text(json.dumps({"region_world": record}))
    card = Path(card_paths(str(folder), rid)[0])
    card.parent.mkdir(parents=True, exist_ok=True)
    if disc:
        picture = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(picture).ellipse([3, 3, size[0] - 4, size[1] - 4], fill=(*GREEN, 255))
    else:
        picture = Image.new("RGB", size, GREEN)
    picture.save(card)
    return folder


def _image(body: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(body))
    assert image.format == "WEBP"
    return image.convert("RGB")


def _near(pixel, colour, slack=14):
    return all(abs(a - b) <= slack for a, b in zip(pixel, colour))


def test_every_kind_of_world_fills_the_same_frame(tmp_path):
    worlds = {"globe": _globe(tmp_path / "g"), "flat": _flat(tmp_path / "f"),
              "region": _region(tmp_path / "r", disc=False),
              "disc": _region(tmp_path / "d", disc=True)}
    for shape, folder in worlds.items():
        assert cp.kind(str(folder)) == shape
        for size in cp.SIZES[:2]:
            image = _image(cp.picture(str(folder), size))
            assert image.size == (size, size // 2), shape
            # Edge to edge: no corner is the backing or black.
            for corner in ((1, 1), (size - 2, 1), (1, size // 2 - 2), (size - 2, size // 2 - 2)):
                pixel = image.getpixel(corner)
                assert max(pixel) > 8, f"{shape} corner {corner} is black"
    with pytest.raises(ValueError):
        cp.picture(str(worlds["globe"]), 999)


def test_the_small_card_picture_is_the_card_picture_shrunk_not_drawn_again(tmp_path, monkeypatch):
    """1.3.1: a small card on a 1x screen asks for 360 px. It is the 720
    card picture resampled, so it looks the same and costs no second
    drawing; the listing still reports the 720 as the card's."""
    folder = str(_globe(tmp_path / "g"))
    card = _image(cp.picture(folder, cp.CARD_SIZE))
    drawn = []
    monkeypatch.setattr(cp, "draw", lambda *args: drawn.append(args) or b"")
    small = _image(cp.picture(folder, 360))
    assert small.size == (360, 180) and not drawn
    expected = card.resize((360, 180))
    assert _near(small.getpixel((180, 90)), expected.getpixel((180, 90)), 20)
    assert cp.listing(folder)["ready"] is True


def test_a_disc_is_whole_and_round_on_a_darkened_backdrop_of_itself(tmp_path):
    image = _image(cp.picture(str(_region(tmp_path / "d", disc=True)), 720))
    centre = image.getpixel((360, 180))
    assert _near(centre, GREEN), centre
    # Beside the disc: its own colour, softened and darkened, not bars.
    side = image.getpixel((40, 180))
    assert not _near(side, GREEN, 6) and side[1] > side[0] and side[1] > side[2], side
    assert sum(side) < sum(centre)
    # The disc is the card's height: its rim reaches the top and bottom
    # edges in the middle, and its round edge shows beside them.
    assert _near(image.getpixel((360, 3)), GREEN, 30)
    assert not _near(image.getpixel((360 - 175, 8)), GREEN, 6)


def test_the_picture_never_reads_the_map_look(tmp_path):
    for folder in (_globe(tmp_path / "g"), _flat(tmp_path / "f"),
                   _region(tmp_path / "r", disc=False)):
        shape = cp.kind(str(folder))
        before = cp.draw(str(folder), shape, 720)
        version = cp.listing(str(folder))["v"]
        (folder / "presentation.json").write_text(json.dumps({
            "map_style": "satellite", "shallows": "plain", "rivers": False,
            "projection": "mollweide", "home_view": "political"}))
        assert cp.draw(str(folder), shape, 720) == before, shape
        assert cp.listing(str(folder))["v"] == version, shape


def test_the_kept_picture_follows_the_world_not_its_views(tmp_path):
    world = _globe(tmp_path / "g")
    listed = cp.listing(str(world))
    assert listed["ready"] is False
    body = cp.picture(str(world), 720)
    assert cp.listing(str(world)) == {**listed, "ready": True}
    assert cp.picture(str(world), 720) == body
    # A rebuild or a sculpt saves new fields: a new version, drawn again.
    _globe(world, rows=40, cols=80)
    changed = cp.listing(str(world))
    assert changed["v"] != listed["v"] and changed["ready"] is False
    assert cp.picture(str(world), 720) != body


def test_the_listing_and_the_route_serve_the_card_picture(tmp_path):
    from studio_routes import library
    _globe(tmp_path / "w")
    entry = library._with_cover({"id": "w", "name": "W"}, str(tmp_path))
    assert set(entry["card"]) == {"v", "ready"}
    (tmp_path / "bare").mkdir()
    (tmp_path / "bare" / "world.json").write_text(json.dumps({"region_world": {}}))
    assert "card" not in library._with_cover({"id": "bare"}, str(tmp_path))
    answer = library.get_card_picture("w", str(tmp_path / "w"), {"size": ["720"]}, {}, {})
    assert answer.content_type == "image/webp" and answer.body[:4] == b"RIFF"
    assert library.get_card_picture("w", str(tmp_path / "w"), {"size": ["13"]}, {}, {}).status == 400
    assert library.get_card_picture("bare", str(tmp_path / "bare"), {}, {}, {}).status == 404
    assert any(route.pattern == "/api/worlds/{world_id}/card-picture"
               for route in library.LIBRARY_ROUTES)


def test_region_and_disc_shelves_wait_for_a_drawable_picture(tmp_path):
    from world.region_worlds import card_paths

    for kind in ("disc", "region"):
        folder = _region(tmp_path / kind, disc=kind == "disc")
        card = Path(card_paths(str(folder), "r1234567890")[0])
        saved = card.read_bytes()
        card.unlink()
        assert cp.listing(str(folder)) is None
        card.write_bytes(saved)
        assert cp.listing(str(folder)) is not None
        assert cp.picture(str(folder), 720)


def test_system_cover_has_a_strip_for_every_ring_and_tracks_all_sources(tmp_path, monkeypatch):
    from world import ring_system
    root = _flat(tmp_path / "system")
    spec = ring_system.preset_spec("coplanar")
    ring_system.save_system(str(root), spec)
    colours = {}
    for entry, colour in zip(spec["rings"], ("red", "green", "blue")):
        folder = _flat(root / "rings" / entry["id"])
        colours[str(folder)] = colour
    monkeypatch.setattr(cp, "_fields_picture", lambda folder, width, height, **kwargs:
                        Image.new("RGB", (width, height), colours[folder]))
    picture = _image(cp.draw(str(root), "flat", 720))
    for y, expected in zip((60, 180, 300), ((255, 0, 0), (0, 128, 0), (0, 0, 255))):
        assert _near(picture.getpixel((360, y)), expected)
    stamp = cp.stamp(str(root))
    (root / "rings/ring-3/world_data.npz").touch()
    assert cp.stamp(str(root)) != stamp
