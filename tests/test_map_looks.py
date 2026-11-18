"""The print looks: each is a whole preset, renders, and reads to every eye.

Woodcut print, Watercolour wash, Medieval portolan, Admiralty chart and Night
atlas are Render Studio art directions (world/cartography.py), map looks of
their own (world/map_appearance.py) and atlas plate looks (world/atlas.py).
A look is only a look if every part of the map is decided -- and drawn in its
own tradition, not just in its own colours (world/map_print_looks.py, the
plate styles in world/atlas.py): these tests hold each to that, draw each
small, check the drawing joins across tiles, and put its line inks through
the colour-vision check the class keys take (tests/test_map_colour_vision.py).
"""
import hashlib
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from world import atlas, map_furniture, map_print_looks, paper_texture
from world import atlas_plate_edits as pe
from world import cartography as cart
from world import render_studio as rs
from world.config import SETTING_CHOICES
from world.map_appearance import MAP_STYLES, grade_colors, ramp_stops, style_options

from test_map_colour_vision import MACHADO, MIN_DELTA_E, _seen
from test_render_studio import world  # noqa: F401  (the synthetic world fixture)

NEW_DIRECTIONS = ("woodcut", "watercolour", "portolan", "admiralty", "night")
NEW_STYLES = ("woodcut", "watercolour", "portolan", "admiralty")
PLATE_LOOKS = ("woodcut", "watercolour", "portolan", "admiralty", "admiralty_navy", "night")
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
    chart = {"resolution": {"width": 800, "height": 400}, "layer_ids": ["compass"],
             "appearance": {"layer_styles": {"compass": {"design": "chart"}}}}
    chart_ops = map_furniture.compass(map_furniture.Look(chart, "compass"), {})
    assert any("Var." in str(op.get("text", "")) for op in chart_ops)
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


@pytest.mark.parametrize("identifier", ("woodcut", "watercolour", "portolan", "admiralty"))
def test_print_looks_draw_their_own_sea_and_relief(world, identifier):  # noqa: F811
    """Each print look draws its sea (cut lines, a wash, a rhumb web, depth
    contours and soundings) and the woodcut and chart their relief (engraving,
    hachures) in their own way -- not the same drawing in other colours."""
    appearance = composed(_direction(identifier))
    plain = deepcopy(appearance)
    plain["map_style"] = "natural"
    source = rs.Source(world)
    tile = rs.tile_grid(512, 512)[0]
    drawn = {}
    for name, look in (("look", appearance), ("plain", plain)):
        plan = rs.plan(world, resolution=512, layers=["ocean", "relief"], appearance=look)
        drawn[name] = {layer: rs.render_tile(source, plan, layer, tile, cache={})
                       for layer in ("ocean", "relief")}
    from world.map_appearance import ramp_stops
    assert ramp_stops(appearance["map_style"]) != ramp_stops("natural")
    if identifier in ("woodcut", "admiralty"):
        assert map_print_looks.look_of({"map_style": identifier}) == identifier
        relief = drawn["look"]["relief"]
        # Ink lines, not a grey shade: one ink, its strength in the alpha.
        assert len({tuple(px) for px in relief[relief[..., 3] > 0][..., :3].reshape(-1, 3)[:2000]}) <= 2
    assert not np.array_equal(drawn["look"]["ocean"], drawn["plain"]["ocean"])


@pytest.mark.parametrize("identifier", ("woodcut", "portolan", "admiralty", "watercolour"))
def test_print_looks_join_across_tiles(world, identifier):  # noqa: F811
    """Everything a print look adds is placed in whole-sheet coordinates from
    the world's own fields, so a sheet drawn in four tiles is the sheet drawn
    in one."""
    plan = rs.plan(world, resolution=256, layers=["ocean", "land", "biomes", "relief"],
                   appearance=composed(_direction(identifier)))
    source = rs.Source(world)
    for layer in ("ocean", "land", "biomes", "relief"):
        whole = rs.render_tile(source, plan, layer, rs.tile_grid(256, 256)[0], cache={})
        pieces = np.zeros_like(whole)
        for tile in rs.tile_grid(256, 64):
            part = rs.render_tile(source, plan, layer, tile, cache={})
            pieces[tile["y"]:tile["y"] + tile["height"], tile["x"]:tile["x"] + tile["width"]] = part
        difference = np.abs(whole.astype(int) - pieces.astype(int))
        # Resampling at a tile's edge may move a value by a step or two;
        # a seam would move it by far more.
        assert difference.max() <= 24 and difference.mean() < 0.5, (layer, difference.max())


def test_print_looks_keep_every_other_look_as_it_was():
    assert map_print_looks.river_profile({"map_style": "natural"}) == (1.0, True)
    assert map_print_looks.letter_face({"map_style": "natural"}, "serif") == "serif"
    assert map_print_looks.river_profile({"map_style": "woodcut"})[1] is False
    assert map_print_looks.letter_face({"map_style": "woodcut"}, "display").startswith("display@")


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
        toned = atlas.toned_stamp(sprite, "forest")
        assert toned.size == sprite.size and toned.getpixel((0, 0))[:3] != (40, 160, 60)
    finally:
        atlas._use_palette("atlas")
    # The default look is drawn exactly as before.
    assert (atlas.PAPER, atlas.INK) == ((232, 219, 190), (58, 46, 34))
    assert atlas.RIVER_INK == (64, 104, 132, 255) and atlas.STAMP_TONE == 0.0
    assert atlas.toned_stamp(sprite) is sprite
    assert atlas.PLATE_STYLE == atlas.PLATE_STYLE_DEFAULT
    assert atlas.LETTERING == atlas.LETTERING_DEFAULT


def test_plate_looks_differ_in_how_they_draw_not_only_in_colour():
    """Four looks that shared the atlas's stamps, lettering and land and
    differed in their sea were the fault this guards: each look sets its
    own ground, relief, coast or sea, stamps and lettering."""
    drawing = {}
    for look in PLATE_LOOKS:
        style = atlas.PLATE_STYLES[look]
        assert set(style) <= set(atlas.PLATE_STYLE_DEFAULT), set(style) - set(atlas.PLATE_STYLE_DEFAULT)
        lettering = atlas.LETTERINGS[look]
        assert set(lettering) <= set(atlas.LETTERING_DEFAULT)
        drawing[look] = (style.get("ground"), style.get("relief"), style.get("sea"),
                         style.get("coast"), style.get("rhumb_roses"), style.get("soundings"),
                         repr(sorted(style.get("stamps", {}).items())), style.get("stamp_cut"),
                         repr(style.get("stamp_duo")), repr(lettering.get("faces")))
    print_looks = [drawing[look] for look in PLATE_LOOKS if look != "night"]
    assert len(set(print_looks)) == len(print_looks)
    for look in ("woodcut", "watercolour", "portolan", "admiralty"):
        changed = [key for key, value in atlas.PLATE_STYLES[look].items()
                   if value != atlas.PLATE_STYLE_DEFAULT[key]]
        assert len(changed) >= 6, (look, changed)
    # A dark sheet letters pale on dark and marks its towns in light.
    night = atlas.LETTERINGS["night"]
    assert sum(night["city"]) > 600 and sum(night["town_halo"]) < 100
    assert sum(night["margin"]) < 120 and sum(night["mark"]) > 500


def test_a_look_may_letter_at_its_own_weight():
    regular = atlas._font(40, "display")
    heavy = atlas._font(40, "display@900")
    canvas = atlas.Image.new("L", (400, 80), 0)
    draw = atlas.ImageDraw.Draw(canvas)
    draw.text((4, 4), "WOODCUT", font=regular, fill=255)
    light_ink = np.asarray(canvas).sum()
    canvas = atlas.Image.new("L", (400, 80), 0)
    draw = atlas.ImageDraw.Draw(canvas)
    draw.text((4, 4), "WOODCUT", font=heavy, fill=255)
    assert np.asarray(canvas).sum() > light_ink * 1.2
    # The cache keeps the two apart.
    assert atlas._font(40, "display") is regular


def test_portolan_letters_its_coasts_and_the_chart_its_soundings():
    assert atlas.PLATE_STYLES["portolan"]["coast_names"] is True
    assert atlas.PLATE_STYLES["portolan"]["rhumb_roses"] >= 2
    assert atlas.PLATE_STYLES["admiralty"]["soundings"] is True
    assert atlas.PLATE_STYLES["admiralty"]["isobaths"]
    assert atlas.PLATE_STYLES["woodcut"]["river_case"] is False
    assert atlas.PLATE_STYLES["woodcut"]["rivers"] < 0.6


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


# ---------------------------------------------------------------------------
# Art pass two: watercolour, gentle hachures, small rhumb webs, turned
# portolan names and the night chart.
# ---------------------------------------------------------------------------

def _wash_noise(shape, value=0.0):
    return np.full(shape, value, dtype=np.float64)


def test_a_watercolour_sea_darkens_offshore_and_pools_at_the_shore():
    out = np.linspace(0.0, 400.0, 801)[None, :]
    flat = _wash_noise(out.shape)
    sea = map_print_looks.wash_sea(out, 2.0, flat, flat, flat - 1.0, flat)
    value = sea @ np.array([0.299, 0.587, 0.114])
    # Darker in the offing than inshore, in steps rather than a chart of depth.
    assert value[0, -1] < value[0, 120] < value[0, 30]
    # The shore's glaze dried darker at its edge than just beyond it.
    assert value[0, 2] < value[0, 20]


def test_watercolour_washes_overlap_darker_and_leave_paper_for_the_light():
    shape = (1, 3)
    first = np.array([[[200, 220, 150]] * 3], dtype=np.float64)
    second = np.array([[[200, 220, 150], [230, 200, 140], [200, 220, 150]]], dtype=np.float64)
    flat = _wash_noise(shape)
    margin = np.array([[0.0, 0.0, 1.0]])
    land = map_print_looks.wash_land(first, second, flat, margin, flat, flat - 1.0, flat - 1.0, flat)
    value = land @ np.array([0.299, 0.587, 0.114])
    assert value[0, 1] < value[0, 0], "two glazes over one another are darker than one"
    paper = np.asarray(map_print_looks.WASH_PAPER, float)
    assert np.allclose(land[0, 2], paper, atol=1.0), "the coast's margin is bare paper"
    # A transparent wash: lighter than the colour it was mixed from.
    assert value[0, 0] > float(first[0, 0] @ np.array([0.299, 0.587, 0.114]))


def test_watercolour_paints_its_stamps_pale_and_drops_the_inked_coast():
    sprite = np.zeros((2, 2, 4), dtype=np.uint8)
    sprite[...] = (30, 40, 30, 255)
    washed = map_print_looks.watercolour_stamps(sprite, "forests")
    assert washed[..., :3].mean() > sprite[..., :3].mean() + 40
    assert washed[0, 0, 3] < 255
    styles = _direction("watercolour")["world"]["appearance"]["layer_styles"]
    assert styles["coastline"]["opacity"] == 0
    try:
        atlas._use_palette("watercolour")
        plate_sprite = atlas.Image.new("RGBA", (8, 8), (30, 40, 30, 255))
        assert atlas.toned_stamp(plate_sprite, "mountain").getpixel((4, 4))[3] < 255
        # A town keeps its body colour over the washes.
        assert atlas.toned_stamp(plate_sprite, "settlement") is plate_sprite
        assert atlas.PLATE_STYLE["sea"] == "wash" and atlas.PLATE_STYLE["road_ink"]
    finally:
        atlas._use_palette("atlas")


def _hachure_window(slope_m_per_km):
    """A small sheet window over a uniform slope."""
    from types import SimpleNamespace
    rows, columns = 24, 48
    # Rising southward: rows are not wrapped as longitude is.
    elevation = (np.arange(rows, dtype=np.float32)[:, None] * 55.0 * slope_m_per_km
                 + 200.0) * np.ones((1, columns), np.float32)
    source = SimpleNamespace(elevation=elevation)
    # The world's steep reference comes from ground much steeper than this.
    source._print_grades = {92: 55.0 * 30.0}
    plan = {"resolution": {"width": 480, "height": 240},
            "window": {"cells": [0.0, 0.0, float(columns), float(rows)]}}
    return SimpleNamespace(source=source, plan=plan, origin=(0, 0), size=(480, 240),
                           land=np.ones((240, 480), bool), km_per_pixel_y=55.0 / 10.0)


def test_chart_hachures_leave_gentle_ground_plain():
    gentle = map_print_looks.hachured_relief(_hachure_window(2.0))
    hilly = map_print_looks.hachured_relief(_hachure_window(28.0))
    assert gentle[..., 3].max() == 0, "two metres a kilometre is level ground on a chart"
    assert hilly[..., 3].max() > 0


def test_a_small_portolan_sheet_thins_its_rhumb_web():
    small_fade, small_quarters = map_print_looks.rhumb_scale(640)
    large_fade, large_quarters = map_print_looks.rhumb_scale(4000)
    assert small_fade < large_fade == 1.0
    assert not small_quarters and large_quarters


def test_portolan_names_turn_across_the_coast(world):
    from types import SimpleNamespace
    rows, columns = 20, 40
    shore = np.tile(np.arange(columns, dtype=np.float32)[None, :] - 10.0, (rows, 1))
    source = SimpleNamespace(_print_shore=shore)
    plan = {"map_style": "portolan", "resolution": {"width": 400, "height": 200},
            "window": {"cells": [0.0, 0.0, float(columns), float(rows)]}}
    records = [{"id": "c:1", "name": "Portus", "row": 10, "column": 11},
               {"id": "c:2", "name": "Inland", "row": 10, "column": 30},
               {"id": "w:1", "name": "Bay", "row": 10, "column": 11, "water": True}]
    turns = map_print_looks.coast_turns(source, plan, records)
    assert set(turns) == {"c:1"}
    nx, ny = turns["c:1"]
    assert nx > 0.99 and abs(ny) < 0.05, "inland is east of a coast running north to south"
    assert map_print_looks.coast_turns(source, {**plan, "map_style": "admiralty"}, records) == {}
    # A turn the label engine is given is written along it, from the place.
    north = {"c:1": (0.0, -1.0)}
    placed, _ = rs.place_labels(records[:1], {}, columns=columns, rows=rows, sheet_width=400,
                                sheet_height=200, window_cells=(0, 0, columns, rows), turns=north)
    entry = placed[0]
    assert entry["placement"] == "across" and abs(entry["angle"] - 90.0) < 1e-6
    assert entry["text_y"] < entry["y"]
    left, top, right, bottom = entry["box"]
    assert bottom - top > right - left, "the box is round the turned name"
    svg = rs.place_labels_svg({"resolution": {"width": 400, "height": 200}, "layer_ids": ["labels", "settlements"],
                               "appearance": cart.clean_appearance(deepcopy(cart.DEFAULTS), rs.LAYER_IDS)},
                              placed)
    assert "rotate(-90.000" in svg


def test_an_author_may_turn_a_name():
    item = {"id": "c:1", "token": "0123456789abcdef", "angle": 30}
    assert cart.clean_label_edits({"world": "w", "items": [item]})["items"][0]["angle"] == 30.0
    with pytest.raises(ValueError):
        cart.clean_label_edits({"world": "w", "items": [{**item, "angle": 120}]})
    records = [{"id": "c:1", "name": "Turned", "row": 5, "column": 5, "label_edit": {"angle": 30.0}}]
    placed, _ = rs.place_labels(records, {}, columns=20, rows=10, sheet_width=400, sheet_height=200)
    assert placed[0]["angle"] == 30.0


def test_the_admiralty_chart_offers_cyan_on_navy():
    from world.map_appearance import clean_custom_ramp
    admiralty = _direction("admiralty")
    navy = admiralty["variants"]["navy"]
    ramp = navy["world"]["appearance"]["custom_ramp"]
    assert clean_custom_ramp(deepcopy(ramp)) == ramp
    assert len(navy["swatches"]) == 5
    # Its depth lines and soundings are inked pale on the dark sea.
    plan = {"appearance": {"custom_ramp": ramp}}
    assert map_print_looks.chart_inks(plan) == map_print_looks.CHART_INKS["navy"]
    assert map_print_looks.chart_inks({"appearance": {}}) == map_print_looks.CHART_INKS["paper"]
    # And on the plates: a palette of its own, chosen in the settings.
    assert "admiralty_navy" in {key for key, _label in SETTING_CHOICES["palette"]}
    letters = atlas.LETTERINGS["admiralty_navy"]
    assert sum(letters["city"]) > 600 and sum(letters["town_halo"]) < 100


def test_watercolour_symbols_read_on_a_whole_world_sheet():
    """A whole-world watercolour sheet draws its trees and mountains larger
    (and so fewer) than the usual fraction of the sheet, which its washes
    swallowed; a regional sheet, and every other look, keeps theirs."""
    from world import map_illustration as mi
    look = composed(_direction("watercolour"))
    plain = composed(_direction("woodcut"))
    whole = {**look, "window": {"whole_world": True}}
    region = {**look, "window": {"whole_world": False}}
    for layer, scale in mi.WATERCOLOUR_WHOLE_SHEET_SCALE.items():
        size, density = mi._style(region, layer)
        bigger, same = mi._style(whole, layer)
        assert bigger == pytest.approx(size * scale) and same == density
        assert scale > 1
        assert mi._style({**plain, "window": {"whole_world": True}}, layer) \
            == mi._style({**plain, "window": {"whole_world": False}}, layer)
