"""The polyhedral world map sheet and the vector map in the icosahedron.

Held here: the vector map draws the icosahedron face by face (no fallback,
nothing drawn outside the twenty triangles); the polyhedral sheet carries
its hex grid, climate bands named down the side, faces, title and, when
asked, glue tabs and the look on screen as a picture; the PDF is paths and
text; the PNG is the size asked for.
"""
from __future__ import annotations

import io
import json
import os
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from world import icosahedral as ico
from world import polyhedral_map as pm
from world import vector_map as vm

from test_vector_map import _fields

SVG_NS = "{http://www.w3.org/2000/svg}"
INKSCAPE = "{http://www.inkscape.org/namespaces/inkscape}"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("polyhedral_world")
    fields = _fields()
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **fields)
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0,
                                                             "axial_tilt_deg": 30.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "icosahedron", "map_style": "natural"}))
    (directory / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": "realm_1", "name": "West"}, {"id": "realm_2", "name": "Eastmarch"}]}))
    picture = np.zeros(fields["elevation"].shape + (3,), dtype=np.uint8)
    picture[...] = (90, 130, 180)
    picture[fields["elevation"] > 0] = (150, 170, 100)
    Image.fromarray(picture).save(directory / "look.png")
    return str(directory)


def _layers(svg):
    root = ET.fromstring(svg)
    return {node.get(f"{INKSCAPE}label"): node for node in root.iter(f"{SVG_NS}g")}, root


def _path_points(node):
    points = []
    for path in node.iter(f"{SVG_NS}path"):
        numbers = [float(v) for v in path.get("d", "").replace("M", " ").replace("L", " ")
                   .replace("Z", " ").replace(",", " ").split()]
        points.extend(zip(numbers[0::2], numbers[1::2]))
    return np.asarray(points)


def test_the_vector_map_draws_the_icosahedron_face_by_face(world):
    document = vm.build_vector_map(world, layers=["ocean", "land", "coastline", "frame"])
    assert document.projection == "icosahedron" and not document.fallback
    assert "drawn equirectangular" not in document.description
    layers, _root = _layers(vm.to_svg(document))
    # Every land and coast point lies on one of the twenty triangles: no
    # shape is drawn across a cut into the sky between them.
    builder = vm._Builder(world, vm.clean_options(layers=["land"]))
    triangles = [ring for ring in builder.lens.outline_rings()]
    assert len(triangles) == 20
    points = np.vstack([_path_points(layers["Land by elevation"]), _path_points(layers["Coastline"])])
    assert len(points) > 200

    def on_a_face(x, y):
        for tri in triangles:
            # Signed distance from each side, in points; the file rounds to
            # a hundredth of a point.
            sides = [((tri[(k + 1) % 3][0] - tri[k][0]) * (y - tri[k][1])
                      - (tri[(k + 1) % 3][1] - tri[k][1]) * (x - tri[k][0]))
                     / np.hypot(*(tri[(k + 1) % 3] - tri[k])) for k in range(3)]
            if all(s >= -0.02 for s in sides) or all(s <= 0.02 for s in sides):
                return True
        return False
    assert all(on_a_face(x, y) for x, y in points)


def test_the_polyhedral_sheet_has_its_hex_grid_bands_faces_and_title(world):
    document = pm.build_polyhedral_map(world, fmt="svg", land="bands", hexes=10, hex_numbers=True,
                                       tabs=True, orientation="pole")
    svg = vm.to_svg(document)
    layers, root = _layers(svg)
    for name in ("Glue tabs", "Ocean", "Land by elevation", "Climate bands", "Band names", "Hex grid", "Hex numbers",
                 "Faces", "Labels", "Title"):
        assert name in layers, name
    texts = [node.text for node in root.iter(f"{SVG_NS}text")]
    assert {"ARCTIC", "TROPICAL", "ANTARCTIC", "EQUATOR", "Polyhedral world map"} <= set(texts)
    assert "0101" in texts and "20" in texts
    # The bands sit at the world's own tilt: Tropical runs to 30°.
    assert texts.count("TROPICAL") == 2
    # Eleven tabs, one per cut edge, each a closed shape.
    tabs = layers["Glue tabs"].find(f"{SVG_NS}path").get("d")
    assert tabs.count("M") == 11 and tabs.count("Z") == 11
    # The faces' outline is the twenty triangles: 19 joined edges once, 11 cut edges twice.
    edges = layers["Faces"].find(f"{SVG_NS}path").get("d")
    assert edges.count("M") == 19 + 2 * 11
    assert "Snyder" in document.description and "glue the tabs" in document.description


def test_a_turned_sheet_drops_the_band_names_and_keeps_land_off_the_cuts(world):
    document = pm.build_polyhedral_map(world, fmt="svg", land="flat", hexes=0, orientation="fewest-cuts")
    layers, _root = _layers(vm.to_svg(document))
    assert "Climate bands" in layers and "Band names" not in layers and "Hex grid" not in layers
    assert "cut edges cross as little land" in document.description


def test_the_look_on_screen_is_warped_onto_the_faces(world):
    picture = os.path.join(world, "look.png")
    document = pm.build_polyhedral_map(world, picture=picture, fmt="svg", land="picture", hexes=5)
    svg = vm.to_svg(document)
    assert "<image" in svg and "data:image/png;base64," in svg
    layers, _root = _layers(svg)
    assert "Land by elevation" not in layers and "Map" in layers
    warped = pm.warp_picture(picture, ico.pole_up(), 220)
    with Image.open(io.BytesIO(warped)) as image:
        pixels = np.asarray(image)
    assert image.size == (220, round(220 / ico.ASPECT))
    # Sky between the triangles is transparent; the faces are opaque.
    assert pixels[2, 2, 3] == 0 and pixels[pixels.shape[0] // 2, pixels.shape[1] // 2, 3] == 255


def test_the_exports_are_paths_text_and_a_picture_of_the_size_asked(world):
    pypdf = pytest.importorskip("pypdf")
    pdf = pm.export_polyhedral_map(world, fmt="pdf", land="bands", hexes=10, size="a4")
    reader = pypdf.PdfReader(pdf["path"])
    page = reader.pages[0]
    xobjects = (page.get("/Resources") or {}).get("/XObject") or {}
    assert not any(xobjects[name].get_object().get("/Subtype") == "/Image" for name in xobjects)
    assert "EQUATOR" in page.extract_text()
    png = pm.export_polyhedral_map(world, fmt="png", size="2k", land="picture", hexes=10,
                                   picture=os.path.join(world, "look.png"))
    with Image.open(png["path"]) as image:
        assert image.width == 2048 and image.format == "PNG"
    assert png["content_type"] == "image/png"


@pytest.mark.parametrize("options, message", [
    ({"fmt": "tiff"}, "PNG, SVG or PDF"),
    ({"fmt": "png", "size": "a3"}, "2K, 4K or 8K"),
    ({"fmt": "svg", "size": "4k"}, "A4, A3"),
    ({"hexes": 7}, "Hexes per face edge are"),
    ({"orientation": "sideways"}, "corner on each pole"),
    ({"land": "paint"}, "Land is"),
])
def test_unclear_choices_are_refused_in_plain_words(options, message):
    with pytest.raises(ValueError, match=message):
        pm.clean_options(**options)


def test_a_picture_sheet_needs_a_picture(world):
    with pytest.raises(ValueError, match="map look"):
        pm.export_polyhedral_map(world, fmt="png", size="2k", land="picture")
