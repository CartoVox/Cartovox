"""Thematic layers of the vector map: geology, soils, climate, resources,
floodplains, deltas, currents, winds and deposits.

The promises held here: each theme is its own named layer an editor shows as
one, off unless ticked (so the default file is the one it always was), drawn
from the saved fields it names, with its key under the map inside its own
layer; arrows point the way the water or air moves; a delta and a deposit
carry their names.
"""
from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import vector_map as vm

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE = "http://www.inkscape.org/namespaces/inkscape"
COLUMNS, ROWS = 144, 72
THEMES = ("geology", "soils", "climate", "resources", "floodplains", "deltas",
          "currents", "winds", "deposits")


def _fields():
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False) + np.pi / COLUMNS
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    elevation = (2600.0 * np.cos(lat2d * 1.6) * np.cos(lon2d - np.pi)
                 + 1800.0 * np.exp(-((lon2d + 0.8) ** 2 + (lat2d + 0.3) ** 2) * 6.0)
                 - 700.0).astype(np.float32)
    land = elevation > 0.0
    # Two bedrock classes split east and west; three soils in bands.
    bedrock = np.where(land, np.where(lon2d > 0, 1, 2), 0).astype(np.int16)
    soil = np.where(land, 1 + (np.abs(lat2d) * 4).astype(np.int16) % 3, 0).astype(np.int16)
    resource = np.where(land & (lat2d > 0), 3, 0).astype(np.int16)
    flood = np.where(land & (np.abs(lat2d - 0.1) < 0.06), 100.0, 0.0).astype(np.float32)
    calm = np.zeros_like(elevation)
    return {"elevation": elevation, "land": land, "biome_id": np.zeros_like(bedrock),
            "realm": np.full_like(bedrock, -1), "lake": np.zeros_like(land),
            "salt_pan": np.zeros_like(land), "drainage_km2": calm,
            "is_river": np.zeros_like(land), "bedrock_id": bedrock, "soil_id": soil,
            "resource_primary_id": resource, "floodplain_width_km": flood,
            # The sea runs east; the year's wind blows north, midwinter's west.
            "current_u": np.full_like(elevation, 0.4), "current_v": calm,
            "wind_u": calm, "wind_v": np.full_like(elevation, 6.0),
            "season_midwinter_wind_u": np.full_like(elevation, -8.0).astype(np.float16),
            "season_midwinter_wind_v": calm.astype(np.float16)}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("vector_themes")
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **_fields())
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "equirectangular", "map_style": "natural"}))
    (directory / "world_summary.json").write_text(json.dumps({
        "deltas": [{"row": 30, "col": 70, "lat": 15.0, "lon": -5.0, "river_id": "R1",
                    "river": "The Old Name", "drainage_km2": 9e5, "reach_km": 120.0,
                    "dy": 1.0, "dx": 0.0, "apex_row": 28, "apex_col": 70,
                    "plain_cells": []}],
        "names": {"world": "Themeland", "rivers": {"R1": "The Saltwash"}},
    }))
    return str(directory)


@pytest.fixture(autouse=True)
def _fixed_climate_and_deposits(monkeypatch):
    from world import deposits, koppen

    def classes(world_dir):
        data = np.load(os.path.join(world_dir, "world_data.npz"))
        return np.where(data["elevation"] > 0, 15, -1).astype(np.int16)   # Cfb

    monkeypatch.setattr(koppen, "classify_saved_world", classes)
    monkeypatch.setattr(deposits, "world_deposits", lambda world_dir, **_: {"deposits": [
        {"lon": 10.0, "lat": 20.0, "mineral": "gold", "mineral_name": "Gold",
         "group": "metals", "label": "Undiscovered gold"},
        {"lon": -40.0, "lat": 5.0, "mineral": "ruby", "mineral_name": "Ruby",
         "group": "gems", "label": "Ruby"},
    ]})


def _svg(world, layers, **options):
    document = vm.build_vector_map(world, layers=layers, **options)
    return document, ET.fromstring(vm.to_svg(document).encode("utf-8"))


def _layer(root, label):
    for group in root.iter(f"{{{SVG_NS}}}g"):
        if group.get(f"{{{INKSCAPE}}}label") == label:
            return group
    return None


def _arrow_directions(group):
    """Mean (dx, dy) of each shaft: the odd-numbered subpaths are heads."""
    path = group.find(f".//{{{SVG_NS}}}path")
    pieces = [piece for piece in path.get("d").split("M") if piece]
    shafts = []
    for piece in pieces[::2]:
        (x0, y0), (x1, y1) = [tuple(map(float, point.split())) for point in piece.split("L")[:2]]
        shafts.append((x1 - x0, y1 - y0))
    return np.array(shafts)


def test_themes_are_off_by_default_and_listed_in_order():
    for theme in THEMES:
        assert theme in vm.LAYER_IDS
        assert theme not in vm.DEFAULT_LAYERS
    order = list(vm.LAYER_IDS)
    # Fills sit on the land and under the lakes; arrows over the rivers.
    assert order.index("land") < order.index("geology") < order.index("lakes")
    assert order.index("rivers") < order.index("currents") < order.index("labels")


def test_each_theme_is_its_own_inkscape_layer_with_its_key(world):
    _document, root = _svg(world, ["ocean", "land", *THEMES, "labels"])
    for label in ("Bedrock geology", "Soils", "Köppen climate", "Resource provinces",
                  "Floodplains", "Deltas", "Ocean currents", "Prevailing winds", "Deposits"):
        group = _layer(root, label)
        assert group is not None, label
        assert group.get(f"{{{INKSCAPE}}}groupmode") == "layer"
        assert group.get("id")
        if label != "Deltas":       # a delta's arms are too short on so coarse a grid
            assert _layer(group, f"{label} key") is not None, label


def test_classes_are_drawn_once_each_in_their_own_colour(world):
    from world.surface import BEDROCK_COLORS, BEDROCK_NAMES
    _document, root = _svg(world, ["geology"])
    group = _layer(root, "Bedrock geology")
    fills = {path.get(f"{{{INKSCAPE}}}label"): path.get("fill")
             for path in group.findall(f"{{{SVG_NS}}}path")}
    for value in (1, 2):
        assert fills[BEDROCK_NAMES[value]] == vm._hex(BEDROCK_COLORS[value])
    assert BEDROCK_NAMES[0] not in fills          # under the sea is not drawn
    key = _layer(group, "Bedrock geology key")
    names = [text.text for text in key.iter(f"{{{SVG_NS}}}text")]
    assert names[0] == "Bedrock geology" and set(names[1:]) == {BEDROCK_NAMES[1], BEDROCK_NAMES[2]}


def test_a_key_grows_the_sheet_and_nothing_else_moves(world):
    plain, _ = _svg(world, ["ocean", "land"])
    keyed, _ = _svg(world, ["ocean", "land", "geology"])
    assert keyed.width_pt == plain.width_pt
    assert keyed.height_pt > plain.height_pt


def test_arrows_point_the_way_the_water_and_the_air_move(world):
    _document, root = _svg(world, ["currents", "winds"])
    east = _arrow_directions(_layer(root, "Ocean currents"))
    assert len(east) > 20 and (east[:, 0] > 0).all() and np.abs(east[:, 1]).max() < 1e-6 + 0.05 * east[:, 0].max()
    north = _arrow_directions(_layer(root, "Prevailing winds"))
    assert (north[:, 1] < 0).all()                # up the sheet is north
    _document, root = _svg(world, ["winds"], wind_season="midwinter")
    west = _arrow_directions(_layer(root, "Midwinter winds"))
    assert (west[:, 0] < 0).all()
    with pytest.raises(ValueError):
        vm.clean_options(wind_season="monsoon")
    assert vm.clean_options()["wind_season"] == "annual"


def test_currents_stay_on_the_sea(world):
    document = vm.build_vector_map(world, layers=["currents"])
    data = np.load(os.path.join(world, "world_data.npz"))
    left, top, width, height = vm._Builder(world, vm.clean_options(layers=["currents"])).box
    arrows = [layer for layer in document.layers if layer.label == "Ocean currents"][0]
    shafts = arrows.items[0].lines[::2]
    for shaft in shafts:
        middle = shaft.mean(axis=0)
        col = int((middle[0] - left) / width * COLUMNS) % COLUMNS
        row = int(np.clip((middle[1] - top) / height * ROWS, 0, ROWS - 1))
        window = data["elevation"][max(0, row - 3):row + 4, max(0, col - 3):col + 4]
        assert (window <= 0).mean() >= 0.3


def test_delta_and_deposit_names_are_live_text(world):
    _document, root = _svg(world, ["land", "deltas", "deposits", "labels"])
    texts = [text.text for text in root.iter(f"{{{SVG_NS}}}text")]
    assert "Saltwash Delta" in texts          # the river's current name, not the saved one
    assert {"Gold", "Ruby"} <= set(texts)
    symbols = _layer(_layer(root, "Deposits"), "Deposit symbols")
    assert symbols.find(f"{{{SVG_NS}}}rect") is not None       # a metal is a square
    assert symbols.find(f"{{{SVG_NS}}}path") is not None       # a gem is a diamond


def test_delta_names_read_as_an_atlas_would():
    assert vm.delta_name("The Nakhlahr") == "Nakhlahr Delta"
    assert vm.delta_name("Wakamarae Water") == "Wakamarae Water Delta"
    assert vm.delta_name("The Running Water of Urutai") == "Delta of the Running Water of Urutai"


def test_the_pdf_draws_every_theme(world):
    document = vm.build_vector_map(world, layers=["ocean", "land", *THEMES, "labels"])
    pdf = vm.to_pdf(document)
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000


def test_a_world_without_a_field_simply_has_no_such_layer(tmp_path, world):
    import shutil
    other = tmp_path / "bare"
    shutil.copytree(world, other)
    fields = dict(np.load(os.path.join(world, "world_data.npz")))
    for name in ("bedrock_id", "current_u", "floodplain_width_km"):
        fields.pop(name)
    np.savez_compressed(other / "world_data.npz", **fields)
    document = vm.build_vector_map(str(other), layers=["land", "geology", "currents", "floodplains"])
    assert [layer.label for layer in document.layers] == ["Land by elevation"]
