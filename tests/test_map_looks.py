"""The print looks: each is a whole preset, renders, and reads to every eye.

Woodcut print, Watercolour wash, Medieval portolan, Admiralty chart and Night
atlas are Render Studio art directions (world/cartography.py), map looks of
their own (world/map_appearance.py) and, but for Night atlas, atlas plate
looks (world/atlas.py). A look is only a look if every part of the map is
decided: these tests hold each to that, draw each small, and put its line
inks through the colour-vision check the class keys take
(tests/test_map_colour_vision.py).
"""
import hashlib
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from world import atlas, map_furniture, paper_texture
from world import atlas_plate_edits as pe
from world import cartography as cart
from world import render_studio as rs
from world.config import SETTING_CHOICES
from world.map_appearance import MAP_STYLES, grade_colors, ramp_stops, style_options

from test_map_colour_vision import MACHADO, MIN_DELTA_E, _seen
from test_render_studio import world  # noqa: F401  (the synthetic world fixture)

NEW_DIRECTIONS = ("woodcut", "watercolour", "portolan", "admiralty", "night")
NEW_STYLES = ("woodcut", "watercolour", "portolan", "admiralty")
PLATE_LOOKS = ("woodcut", "watercolour", "portolan", "admiralty")
#: What a whole look decides on a world sheet.
WORLD_LAYERS = ("relief", "coastline", "rivers", "roads", "sea_lanes", "borders", "contours",
                "graticule", "labels", "captions", "settlements", "landmarks", "mountains",
                "forests", "compass", "scale_bar", "cartouche", "legend", "border", "inset",
                "paper", "vignette")
FURNITURE = ("compass", "scale_bar", "cartouche", "legend", "border", "inset")


def _direction(identifier):
    return next(item for item in cart.ART_DIRECTIONS if item["id"] == identifier)


def composed(direction, context="world"):
    """A direction over the defaults, as web/render-art-directions.js composes it."""
    result = deepcopy(cart.DEFAULTS)
    patch = direction[context]["appearance"]
    result["art_direction"] = direction["id"]
    for key in ("map_style", "filter", "ocean_bands", "stamp_style"):
        if key in patch:
            result[key] = patch[key]
    for key in ("label_layout", "scene", "lighting"):
        if key in patch:
            result[key] = {**result[key], **deepcopy(patch[key])}
    for layer, style in patch.get("layer_styles", {}).items():
        result["layer_styles"][layer] = {**result["layer_styles"].get(layer, {}), **deepcopy(style)}
    return cart.clean_appearance(result, rs.LAYER_IDS)


@pytest.mark.parametrize("identifier", NEW_DIRECTIONS)
def test_each_look_is_a_complete_preset(identifier):
    direction = _direction(identifier)
    world_look = direction["world"]["appearance"]
    assert world_look["map_style"] in MAP_STYLES
    assert world_look["stamp_style"] in ("drawn", "painted", "line_art")
    styles = world_look["layer_styles"]
    assert set(WORLD_LAYERS) <= set(styles), set(WORLD_LAYERS) - set(styles)
    for layer in ("coastline", "rivers", "roads", "sea_lanes", "borders", "settlements", "labels"):
        assert styles[layer]["color"].startswith("#")
    assert {"color", "halo_color", "halo_width", "font", "water_color"} <= set(styles["labels"])
    for layer in FURNITURE:
        assert styles[layer]["design"] in map_furniture.DESIGNS[layer]
    assert styles["paper"]["design"] in paper_texture.DESIGNS
    assert len(direction["swatches"]) == 5
    assert set(direction["settlement"]["colors"]) == {"paper", "land", "water", "road", "roof", "ink"}
    for context in ("world", "local"):
        assert composed(direction, context)["art_direction"] == identifier
    # The closer sheets and large maps take the direction's look and inks.
    from world import closer_sheet
    assert closer_sheet.direction_look(identifier) == world_look["map_style"]
    assert set(closer_sheet.direction_inks(identifier)) == {"river", "coast", "border", "road", "lettering"}


@pytest.mark.parametrize("style", sorted(MAP_STYLES))
def test_every_map_look_resolves_its_ramps_and_grading(style):
    land, sea = ramp_stops(style)
    assert len(land) == 10 and len(sea) == 8
    graded = grade_colors(np.array([[120.0, 160.0, 100.0]]), style)
    assert graded.shape == (1, 3) and np.isfinite(graded).all()
    assert style in {row["id"] for row in style_options()}


def test_the_print_looks_offer_their_own_paper_and_rose():
    for design in ("cold_press", "woodgrain"):
        xs = np.arange(64, dtype=np.float64) + .5
        dark = paper_texture.darkness(design, xs, xs, 6.0, 11)
        assert dark.shape == (64, 64) and np.isfinite(dark).all()
        assert 0.0 <= dark.min() and dark.max() <= 1.0 and dark.std() > 0.005
    plan = {"resolution": {"width": 800, "height": 400}, "layer_ids": ["compass"],
            "appearance": {"layer_styles": {"compass": {"design": "wind_rose"}}}}
    ops = map_furniture.compass(map_furniture.Look(plan, "compass"), {})
    web = [op for op in ops if op.get("web")]
    assert len(web) == 32
    # A drag picks the rose up by the rose: its box leaves the rhumb web out.
    box = map_furniture.extents(plan, None, ["compass"])["compass"]["box"]
    assert box[2] - box[0] < 20


def test_new_looks_render_small_and_differ(world, tmp_path):  # noqa: F811
    source = Path(world) / "world_data.npz"
    before = hashlib.sha256(source.read_bytes()).digest()
    layers = ["ocean", "land", "biomes", "relief", "lakes", "rivers", "coastline", "contours",
              "graticule", "roads", "borders", "settlements", "labels", "compass", "scale_bar",
              "cartouche", "border", "paper", "vignette"]
    hashes = set()
    for identifier in NEW_DIRECTIONS:
        direction = _direction(identifier)
        out = tmp_path / identifier
        manifest = rs.render(world, str(out), resolution=320, base="full", layers=layers,
                             detail=direction["world"]["detail"], appearance=composed(direction))
        pixels = np.asarray(rs.flatten(manifest, str(out)))
        assert pixels.shape[:2] == (160, 320)
        hashes.add(hashlib.sha256(pixels.tobytes()).digest())
    assert len(hashes) == len(NEW_DIRECTIONS)
    assert hashlib.sha256(source.read_bytes()).digest() == before


@pytest.mark.parametrize("vision", sorted(MACHADO))
@pytest.mark.parametrize("identifier", [item["id"] for item in cart.ART_DIRECTIONS])
def test_line_inks_stay_apart_for_red_green_colour_blind_readers(identifier, vision):
    """Rivers and roads are both solid lines: they must differ in colour as
    the reader sees it. Borders are dashed, so the dash tells them apart."""
    styles = _direction(identifier)["world"]["appearance"]["layer_styles"]
    rivers, roads = (_seen(styles[layer]["color"], MACHADO[vision]) for layer in ("rivers", "roads"))
    assert float(np.linalg.norm(rivers - roads)) >= MIN_DELTA_E
    # Names stand off their halo for every reader.
    labels = styles["labels"]
    for ink in ("color", "water_color"):
        ink_seen, halo_seen = (_seen(labels[key], MACHADO[vision]) for key in (ink, "halo_color"))
        assert abs(float(ink_seen[0] - halo_seen[0])) >= 35


@pytest.mark.parametrize("look", PLATE_LOOKS)
def test_each_plate_look_sets_ground_paper_and_inks(look):
    assert look in {key for key, _label in SETTING_CHOICES["palette"]}
    paint, fallback, *sea = atlas.PALETTES[look]
    assert set(paint) == set(atlas._ATLAS_PAINT)
    assert len(sea) == 3 and len(fallback) == 3
    assert set(atlas.ATLAS_INKS["atlas"]) <= set(atlas.ATLAS_INKS[look])
    try:
        atlas._use_palette(look)
        assert atlas.PAPER == atlas.ATLAS_INKS[look]["paper"]
        assert atlas.SEA_LINE == atlas.ATLAS_INKS[look]["sea_line"]
        sprite = atlas.Image.new("RGBA", (4, 4), (40, 160, 60, 200))
        toned = atlas.toned_stamp(sprite)
        assert toned.size == sprite.size and toned.getpixel((0, 0))[3] == 200
    finally:
        atlas._use_palette("atlas")
    # The default look is drawn exactly as before.
    assert (atlas.PAPER, atlas.INK) == ((232, 219, 190), (58, 46, 34))
    assert atlas.RIVER_INK == (64, 104, 132, 255) and atlas.STAMP_TONE == 0.0
    assert atlas.toned_stamp(sprite) is sprite


def test_a_plate_keeps_a_look_of_its_own():
    doc, _made = pe.apply_change(pe.empty(), {"plate": "01-karak", "look": "portolan"})
    assert doc["plates"]["01-karak"]["look"] == "portolan"
    assert pe.PlateLook(doc, "01-karak.webp").palette == "portolan"
    with pytest.raises(ValueError):
        pe.apply_change(doc, {"plate": "01-karak", "look": "neon"})
    cleared, _made = pe.apply_change(doc, {"plate": "01-karak", "reset": "look"})
    assert "01-karak" not in cleared["plates"]
    assert pe.normalise({"plates": {"01-karak": {"look": "neon"}}})["plates"] == {}


def test_plates_in_different_looks_are_never_drawn_at_once(monkeypatch):
    """Plates are drawn side by side on threads and a plate's look is the
    atlas module's state: a plate in another look waits its turn."""
    import threading
    import time
    seen, active = [], {}
    lock = threading.Lock()

    @atlas._in_plate_look
    def fake(grid, cfg, elev, land, hydro, biome_id, canopy, out_path, furniture=True, plate_edits=None):
        with lock:
            active[threading.get_ident()] = atlas.PAPER
            seen.append(set(active.values()))
        time.sleep(0.02)
        with lock:
            active.pop(threading.get_ident())

    looks = ["woodcut", "portolan", "woodcut", "admiralty", "portolan", None]
    threads = [threading.Thread(target=fake, args=(None, type("Cfg", (), {"palette": "atlas"})(),
                                                    None, None, None, None, None, f"p{index}.webp"),
                                kwargs={"furniture": False,
                                        "plate_edits": pe.PlateLook({"plates": {f"p{index}": {"look": look}}}
                                                                    if look else None, f"p{index}")})
               for index, look in enumerate(looks)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert all(len(papers) == 1 for papers in seen)
    assert atlas.PAPER == atlas.ATLAS_INKS["atlas"]["paper"]
