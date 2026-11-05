"""Photoshop files as an import (world/import_psd.py).

The files are written by tests/psd_fixtures.py from the format's own
specification, so where every layer sits, and what it holds, is known.
"""
from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from tests.psd_fixtures import noisy_rgba, placed, rgba, stacked, write_psd
from world import import_psd as psd

WIDTH, HEIGHT = 60, 40


def _decoded(entry) -> np.ndarray:
    header, _, encoded = entry["data_url"].partition(",")
    assert header == "data:image/png;base64"
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
        assert image.format == "PNG"
        return np.asarray(image.convert("RGBA"))


def _png(pixels: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(pixels, "RGBA").save(buffer, format="PNG")
    return buffer.getvalue()


def map_layers():
    """A painted sheet as a map-maker keeps it: sea fill, land at an offset,
    a heightmap, rivers hanging off the left edge, lettering on top."""
    height = np.zeros((30, 50, 4), np.uint8)
    height[..., :3] = np.linspace(0, 255, 50, dtype=np.uint8)[None, :, None]
    height[..., 3] = 255
    return [
        {"name": "Background", "pixels": rgba(HEIGHT, WIDTH, (40, 80, 160))},
        {"name": "Land", "left": 5, "top": 7, "pixels": noisy_rgba(20, 30, 1)},
        {"name": "Höhe", "left": 4, "top": 3, "pixels": height},
        {"name": "Rivers", "left": -4, "top": 33, "pixels": noisy_rgba(12, 14, 2, opaque_share=0.3)},
        {"name": "Labels", "left": 30, "top": 1, "pixels": rgba(6, 20, (0, 0, 0))},
    ]


def test_layer_names_suggest_their_part():
    cases = {
        "Land": "main", "Coastline": "main", "Sea mask": "main", "Water-mask": "main",
        "ocean": "main", "Küste": "main", "Côte": "main", "Tierra": "main", "Ląd": "main",
        "Heightmap": "height", "Elevation": "height", "DEM": "height", "Relief": "height",
        "Höhenkarte": "height", "Wysokość": "height", "Elevação": "height",
        "Mountains": "mountains", "Mountain ranges": "mountains", "Gebirge": "mountains",
        "Montañas": "mountains", "Góry": "mountains",
        "Rivers": "rivers", "lakes": "rivers", "Flüsse": "rivers", "Rivières": "rivers",
        "Ríos": "rivers", "Rzeki": "rivers", "River water": "rivers",
        "Biomes": "biome", "Vegetation": "biome", "Végétation": "biome", "Roślinność": "biome",
        "Köppen": "koppen", "koppen zones": "koppen", "Climate": "koppen", "Klima": "koppen",
        "Plates": "tectonic", "Tectonic": "tectonic", "Tektonische Platten": "tectonic",
        "Płyty": "tectonic", "Plaques tectoniques": "tectonic",
        "Labels": "ignore", "Text": "ignore", "Frame": "ignore", "Border": "ignore",
        "Compass rose": "ignore", "Paper texture": "ignore", "Background": "ignore",
        "Layer 1": "ignore", "": "ignore", "Marsh": "ignore",
    }
    assert {name: psd.suggest_role(name) for name in cases} == cases


@pytest.mark.parametrize("compression", [0, 1])
@pytest.mark.parametrize("order", [(-1, 0, 1, 2), (0, 1, 2, -1)])
def test_layers_are_listed_top_first_with_their_suggested_parts(compression, order):
    data = write_psd(WIDTH, HEIGHT, map_layers(), compression=compression, channel_order=order)
    listing = psd.list_layers(data, "Valoria.psd")
    assert listing["flat"] is False
    assert listing["psd"] == {"name": "Valoria.psd", "width": WIDTH, "height": HEIGHT, "layers": 5}
    rows = [(row["id"], row["name"], row["kind"], row["suggested"]) for row in listing["rows"]]
    assert rows == [
        ("composite", "", "composite", "ignore"),
        ("layer-4", "Labels", "layer", "ignore"),
        ("layer-3", "Rivers", "layer", "rivers"),
        ("layer-2", "Höhe", "layer", "height"),
        ("layer-1", "Land", "layer", "main"),
        ("layer-0", "Background", "layer", "ignore"),
    ]
    for row in listing["rows"]:
        with Image.open(io.BytesIO(base64.b64decode(row["thumbnail"].partition(",")[2]))) as thumb:
            assert max(thumb.size) <= psd.THUMBNAIL_SIDE
            assert thumb.size == (60, 40)


@pytest.mark.parametrize("compression", [0, 1])
def test_each_layer_is_placed_at_its_offset_on_the_whole_sheet(compression):
    """Raw and PackBits channels, a layer hanging off the sheet's edge, and
    the transparent pixels around it: pixel for pixel what Photoshop shows."""
    layers = map_layers()
    data = write_psd(WIDTH, HEIGHT, layers, compression=compression)
    out = psd.extract(data, "Valoria.psd", {"layer-1": "main", "layer-2": "height",
                                            "layer-3": "rivers", "layer-4": "ignore"})
    assert out["main"]["name"] == "Valoria - Land.png"
    assert set(out["guides"]) == {"height", "rivers"}
    assert out["guides"]["height"]["name"] == "Valoria - Höhe.png"
    assert np.array_equal(_decoded(out["main"]), placed(WIDTH, HEIGHT, layers[1]))
    assert np.array_equal(_decoded(out["guides"]["height"]), placed(WIDTH, HEIGHT, layers[2]))
    rivers = _decoded(out["guides"]["rivers"])
    assert np.array_equal(rivers, placed(WIDTH, HEIGHT, layers[3]))
    assert rivers[33, 0, 3] == layers[3]["pixels"][0, 4, 3]       # cut at the left edge
    assert (rivers[:33, :, 3] == 0).all()
    assert out["main"]["size"] == len(base64.b64decode(out["main"]["data_url"].partition(",")[2]))


def test_the_layers_reach_the_readers_exactly_as_the_same_pngs_would():
    """A role fed from a .psd is the PNG upload it replaces: the coastline
    reader and every guide reader see the same numbers."""
    from world.import_guides import read_guide
    from world.import_workshop import read_source
    layers = map_layers()
    data = write_psd(WIDTH, HEIGHT, layers, compression=1)
    out = psd.extract(data, "Valoria.psd", {"layer-1": "main", "layer-2": "height",
                                            "layer-3": "rivers", "layer-0": "biome"})
    from_psd = read_source(base64.b64decode(out["main"]["data_url"].partition(",")[2]), "Land.png")
    from_png = read_source(_png(placed(WIDTH, HEIGHT, layers[1])), "Land.png")
    for key in ("field", "rgb", "alpha"):
        assert np.array_equal(from_psd[key], from_png[key]), key
    for kind, index in (("height", 2), ("rivers", 3), ("biome", 0)):
        extracted = base64.b64decode(out["guides"][kind]["data_url"].partition(",")[2])
        by_psd = read_guide(extracted, "guide.png", from_png, kind=kind)
        by_png = read_guide(_png(placed(WIDTH, HEIGHT, layers[index])), "guide.png", from_png, kind=kind)
        for key in ("field", "rgb", "alpha"):
            left, right = by_psd[key], by_png[key]
            assert (left is None and right is None) or np.array_equal(left, right), (kind, key)


def test_the_extracted_files_travel_as_ordinary_guide_uploads():
    from world.import_guides import decode_guides
    data = write_psd(WIDTH, HEIGHT, map_layers())
    out = psd.extract(data, "Valoria.psd", {"layer-1": "main", "layer-3": "rivers"})
    guides, follow = decode_guides({"follow_biomes": True, **out["guides"]}, 10 ** 7)
    assert set(guides) == {"rivers"} and follow is True
    assert guides["rivers"]["filename"] == "Valoria - Rivers.png"
    assert guides["rivers"]["data"].startswith(b"\x89PNG")


def test_the_whole_picture_is_the_main_map_when_no_name_says_land():
    layers = [{"name": "Layer 1", "pixels": rgba(HEIGHT, WIDTH, (10, 20, 30))},
              {"name": "Rivers", "left": 3, "top": 3, "pixels": rgba(5, 5, (0, 0, 255))}]
    composite = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    composite[:, WIDTH // 2:] = (200, 180, 120)
    data = write_psd(WIDTH, HEIGHT, layers, composite=composite)
    listing = psd.list_layers(data, "map.psd")
    assert [(row["id"], row["suggested"]) for row in listing["rows"]] == [
        ("composite", "main"), ("layer-1", "rivers"), ("layer-0", "ignore")]
    out = psd.extract(data, "map.psd", {"composite": "main"})
    assert out["main"]["name"] == "map.png"
    picture = _decoded(out["main"])
    assert np.array_equal(picture[..., :3], composite) and (picture[..., 3] == 255).all()


def test_a_file_saved_without_its_flattened_picture_is_stacked_from_its_layers():
    layers = map_layers()
    data = write_psd(WIDTH, HEIGHT, layers)          # the flattened picture is blank white
    listing = psd.list_layers(data, "map.psd")
    assert "no_composite" in listing["notes"]
    out = psd.extract(data, "map.psd", {"composite": "main"})
    assert np.array_equal(_decoded(out["main"]), stacked(WIDTH, HEIGHT, layers))


def test_hidden_layers_are_listed_but_left_out():
    layers = map_layers()
    layers[1]["hidden"] = True
    listing = psd.list_layers(write_psd(WIDTH, HEIGHT, layers), "map.psd")
    land = next(row for row in listing["rows"] if row["name"] == "Land")
    assert land["visible"] is False and land["suggested"] == "ignore"
    assert listing["rows"][0]["suggested"] == "main"


def test_a_group_is_offered_whole_and_its_members_one_by_one():
    """Photoshop stores a group bottom-up: its end marker, its members, then
    the folder record that names it."""
    lines = rgba(4, 10, (0, 0, 255))
    lakes = rgba(6, 6, (0, 0, 200))
    layers = [
        {"name": "Land", "pixels": noisy_rgba(HEIGHT, WIDTH, 3)},
        {"name": "</Layer group>", "section": 3},
        {"name": "lines", "left": 2, "top": 2, "pixels": lines},
        {"name": "Lakes", "left": 20, "top": 10, "pixels": lakes},
        {"name": "Hidden sketch", "left": 0, "top": 0, "pixels": rgba(3, 3, (9, 9, 9)), "hidden": True},
        {"name": "Water", "section": 1},
        {"name": "Notes", "pixels": rgba(2, 2, (0, 0, 0))},
    ]
    listing = psd.list_layers(write_psd(WIDTH, HEIGHT, layers), "map.psd")
    rows = [(row["name"], row["kind"], row["depth"], row["suggested"]) for row in listing["rows"]]
    assert rows == [
        ("", "composite", 0, "ignore"),
        ("Notes", "layer", 0, "ignore"),
        ("Water", "group", 0, "main"),
        ("Hidden sketch", "layer", 1, "ignore"),
        ("Lakes", "layer", 1, "ignore"),         # inside a group that already plays a part
        ("lines", "layer", 1, "ignore"),
        ("Land", "layer", 0, "ignore"),          # the main map is taken by the group
    ]
    assert listing["psd"]["layers"] == 5
    out = psd.extract(write_psd(WIDTH, HEIGHT, layers), "map.psd",
                      {"group-5": "rivers", "layer-0": "main", "layer-3": "biome"})
    expected = stacked(WIDTH, HEIGHT, layers[2:5])  # the hidden sketch stays out
    assert np.array_equal(_decoded(out["guides"]["rivers"]), expected)
    assert np.array_equal(_decoded(out["guides"]["biome"]), placed(WIDTH, HEIGHT, layers[3]))


def test_adjustment_layers_and_empty_layers_are_not_listed():
    layers = map_layers()[:2] + [
        {"name": "Curves", "extra_keys": [b"curv"], "left": 0, "top": 0,
         "pixels": rgba(HEIGHT, WIDTH, (0, 0, 0), 0)},
        {"name": "Empty"},
    ]
    listing = psd.list_layers(write_psd(WIDTH, HEIGHT, layers), "map.psd")
    assert [row["name"] for row in listing["rows"]] == ["", "Land", "Background"]


def test_a_file_without_layers_is_one_flat_picture():
    composite = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    composite[5:30, 10:50] = (120, 160, 90)
    for data in (write_psd(WIDTH, HEIGHT, composite=composite, compression=1),
                 write_psd(WIDTH, HEIGHT, [{"name": "Background",
                                            "pixels": rgba(HEIGHT, WIDTH, (1, 2, 3))}],
                           composite=composite)):
        listing = psd.list_layers(data, "Flat map.psd")
        assert listing["flat"] is True and listing["rows"] == []
        assert listing["main"]["name"] == "Flat map.png"
        assert np.array_equal(_decoded(listing["main"])[..., :3], composite)


def test_cmyk_and_lab_documents_arrive_in_rgb():
    cyan = np.zeros((HEIGHT, WIDTH, 5), np.uint8)
    cyan[..., :4] = 255
    cyan[..., 0] = 0                      # full cyan ink, stored inverted
    cyan[..., 4] = 255
    data = write_psd(WIDTH, HEIGHT, [{"name": "Land", "pixels": cyan}, {"name": "Rivers", "pixels": cyan}],
                     mode=4, composite=cyan[..., :4])
    assert "cmyk" in psd.list_layers(data, "c.psd")["notes"]
    out = psd.extract(data, "c.psd", {"layer-0": "main", "composite": "ignore"})
    assert tuple(_decoded(out["main"])[0, 0]) == (0, 255, 255, 255)
    grey = np.full((HEIGHT, WIDTH, 4), 128, np.uint8)
    grey[..., 3] = 255
    composite = np.full((HEIGHT, WIDTH, 3), 128, np.uint8)
    composite[0, 0] = (255, 128, 128)
    data = write_psd(WIDTH, HEIGHT, [{"name": "Land", "pixels": grey}, {"name": "Sea", "pixels": grey}],
                     mode=9, composite=composite)
    assert "lab" in psd.list_layers(data, "l.psd")["notes"]
    out = psd.extract(data, "l.psd", {"layer-0": "main", "composite": "height"})
    assert np.abs(_decoded(out["main"])[0, 0, :3].astype(int) - 119).max() <= 2
    flat = _decoded(out["guides"]["height"])
    assert flat[0, 0, :3].min() >= 250 and np.abs(flat[1, 1, :3].astype(int) - 119).max() <= 2


@pytest.mark.parametrize("depth", [16, 32])
def test_deep_documents_are_refused_with_a_way_forward(depth):
    data = write_psd(WIDTH, HEIGHT, depth=depth)
    with pytest.raises(psd.PsdError) as refused:
        psd.list_layers(data, "deep.psd")
    assert refused.value.code == "deep"
    assert "8 bits per channel" in str(refused.value) and "16-bit PNG" in str(refused.value)


def test_large_documents_and_oversized_sheets_are_refused():
    with pytest.raises(psd.PsdError) as refused:
        psd.list_layers(write_psd(WIDTH, HEIGHT, version=2), "big.psb")
    assert refused.value.code == "psb"
    huge = bytearray(write_psd(WIDTH, HEIGHT))
    huge[14:22] = (12_000).to_bytes(4, "big") + (12_000).to_bytes(4, "big")
    with pytest.raises(psd.PsdError) as refused:
        psd.list_layers(bytes(huge), "huge.psd")
    assert refused.value.code == "too_large"
    with pytest.raises(psd.PsdError) as refused:
        psd.list_layers(b"\x89PNG not a psd", "x.psd")
    assert refused.value.code == "not_psd"


def test_a_cut_short_file_is_refused_not_misread():
    data = write_psd(WIDTH, HEIGHT, map_layers(), compression=1)
    for cut in (40, len(data) // 2):
        with pytest.raises(psd.PsdError) as refused:
            psd.list_layers(data[:cut], "cut.psd")
        assert refused.value.code == "damaged"


def test_each_part_comes_from_one_layer_and_there_is_one_main_map():
    data = write_psd(WIDTH, HEIGHT, map_layers())
    with pytest.raises(psd.PsdError, match="one layer only"):
        psd.extract(data, "m.psd", {"layer-1": "main", "composite": "main"})
    with pytest.raises(psd.PsdError, match="main map"):
        psd.extract(data, "m.psd", {"layer-3": "rivers"})
    with pytest.raises(psd.PsdError, match="not in this"):
        psd.extract(data, "m.psd", {"layer-99": "main"})


def test_the_route_lists_then_extracts_and_refuses_by_code(tmp_path):
    from studio_routes.actions import dispatch_action_route
    context = {"worlds_root": lambda: str(tmp_path)}
    data_url = "data:image/vnd.adobe.photoshop;base64," + base64.b64encode(
        write_psd(WIDTH, HEIGHT, map_layers(), compression=1)).decode()
    listed = dispatch_action_route("/api/import-workshop/psd", context=context,
                                   body={"step": "layers", "filename": "Valoria.psd", "data_url": data_url})
    assert listed.status == 200, listed.body
    roles = {row["id"]: row["suggested"] for row in listed.body["rows"]}
    built = dispatch_action_route("/api/import-workshop/psd", context=context, body={
        "step": "extract", "filename": "Valoria.psd", "data_url": data_url, "roles": roles})
    assert built.status == 200, built.body
    assert built.body["main"]["name"] == "Valoria - Land.png"
    assert set(built.body["guides"]) == {"height", "rivers"}
    deep = "data:image/vnd.adobe.photoshop;base64," + base64.b64encode(
        write_psd(WIDTH, HEIGHT, depth=16)).decode()
    refused = dispatch_action_route("/api/import-workshop/psd", context=context,
                                    body={"step": "layers", "filename": "d.psd", "data_url": deep})
    assert refused.status == 400 and refused.body["code"] == "deep"
    wrong = dispatch_action_route("/api/import-workshop/psd", context=context,
                                  body={"step": "flatten", "data_url": data_url})
    assert wrong.status == 400
