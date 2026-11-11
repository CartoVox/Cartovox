"""Cartographic recipes must preserve data and reproduce their exported drawing."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import cartography as cart, render_studio as rs
from test_render_studio import world  # shared small saved-world fixture


def test_recipes_render_distinct_drawings_without_changing_world(world, tmp_path):
    source = Path(world) / "world_data.npz"
    before = hashlib.sha256(source.read_bytes()).digest()
    hashes = set()
    for recipe in cart.RECIPES:
        destination = tmp_path / recipe["id"]
        manifest = rs.render(world, str(destination), resolution=512,
            base=recipe["base"], layers=recipe["layers"], appearance=recipe["appearance"])
        pixels = rs.flatten(manifest, str(destination))
        assert pixels.size == (512, 256)
        hashes.add(hashlib.sha256(pixels.tobytes()).digest())
        expected = cart.clean_appearance(recipe["appearance"], rs.LAYER_IDS)
        expected['map_style'] = manifest['map_style']
        assert manifest["appearance"] == expected
    assert len(hashes) == len(cart.RECIPES)
    assert hashlib.sha256(source.read_bytes()).digest() == before


@pytest.mark.parametrize("layer", ["realms", "contours", "settlements", "compass", "scale_bar", "vignette", "paint", "mountains", "forests", "clouds"])
def test_new_layers_have_identical_pixels_across_tile_boundaries(world, layer):
    appearance = {"layer_styles": {layer: {"opacity": .6, "size": 2, "width": 2}}, "scale_unit": "mi"}
    plan = rs.plan(world, resolution=512, layers=[layer], appearance=appearance)
    source = rs.Source(world)
    whole = rs.render_tile(source, plan, layer, rs.tile_grid(512, 512)[0])
    tiled = np.zeros_like(whole)
    cache = {}
    for tile in rs.tile_grid(512, 128):
        pixels = rs.render_tile(source, plan, layer, tile, cache=cache)
        tiled[tile["y"]:tile["y"]+tile["height"], tile["x"]:tile["x"]+tile["width"]] = pixels
    assert np.array_equal(whole, tiled)
    assert whole[..., 3].max() > 0


def test_layer_order_changes_export_and_preview_reproduces_it(world, tmp_path):
    options = {"layers": ["ocean", "land", "contours"], "layer_order": ["land", "contours", "ocean"],
        "appearance": {"filter": "sepia", "layer_styles": {"ocean": {"opacity": .25}, "land": {"color": "#cc8855"}}}}
    manifest = rs.render(world, str(tmp_path / "bundle"), resolution=512, **options)
    assert manifest["composite_order"] == ["land", "contours", "ocean"]
    assert [x["id"] for x in manifest["layers"]] == manifest["composite_order"]
    expected = np.asarray(rs.flatten(manifest, str(tmp_path / "bundle")))
    rs.preview(world, str(tmp_path / "preview.png"), width=512, **options)
    assert np.array_equal(expected, np.asarray(Image.open(tmp_path / "preview.png")))
    restored = rs.render(world, str(tmp_path / "restored"), resolution=512,
        base=manifest["base"], layers=manifest["composite_order"], layer_order=manifest["composite_order"],
        appearance=manifest["appearance"])
    assert np.array_equal(expected, np.asarray(rs.flatten(restored, str(tmp_path / "restored"))))


def test_alpha_composition_of_translucent_layers_matches_source_over(tmp_path):
    Image.new("RGBA", (1, 1), (255, 0, 0, 128)).save(tmp_path / "red.png")
    Image.new("RGBA", (1, 1), (0, 0, 255, 128)).save(tmp_path / "blue.png")
    manifest = {"layers": [{"file": "red.png"}, {"file": "blue.png"}]}
    result = rs.flatten(manifest, str(tmp_path)).getpixel((0, 0))
    expected = Image.alpha_composite(Image.open(tmp_path / "red.png"), Image.open(tmp_path / "blue.png")).getpixel((0, 0))
    assert max(abs(a-b) for a, b in zip(result, expected)) <= 1
    assert result[3] > 190


@pytest.mark.parametrize("appearance", [
    {"layer_styles": {"land": {"opacity": float("nan")}}},
    {"layer_styles": {"land": {"opacity": 3}}},
    {"layer_styles": {"land": {"color": "url(https://example.com)"}}},
    {"layer_styles": {"imaginary": {"opacity": 1}}},
    {"contour_interval": 0}, {"graticule_step": -1}, {"ocean_bands": 3.5},
    {"filter": "script"}, {"map_style": "missing"}, {"scale_unit": "furlong"},
    {"layer_styles": []}, {"unexpected": True},
])
def test_invalid_appearance_is_rejected_before_rendering(world, appearance):
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, appearance=appearance)


@pytest.mark.parametrize("order", [["ocean", "ocean"], ["unknown"], "ocean", [None]])
def test_invalid_layer_order_is_rejected(world, order):
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, layer_order=order)


def test_missing_realms_are_transparent_and_realm_zero_is_valid(world, tmp_path):
    source = rs.Source(world)
    source.realm[:] = -1
    plan = rs.plan(world, resolution=256, layers=["realms"])
    tile = rs.tile_grid(256)[0]
    assert not rs.render_tile(source, plan, "realms", tile)[..., 3].any()
    source.realm[source.elevation > 0] = 0
    assert rs.render_tile(source, plan, "realms", tile)[..., 3].any()
    assert rs.availability(source)["realms"]["available"]


def test_new_palettes_are_available_to_live_maps_and_legends():
    from world.map_appearance import MAP_STYLES, grade_hex, ramp_stops
    for name in ("fantasy", "paper", "blueprint"):
        assert name in MAP_STYLES
        assert grade_hex("#448866", name).startswith("#")
        assert len(ramp_stops(name)[0]) == 10


def test_http_options_forward_appearance_and_order():
    from studio_routes.world_actions import render_studio_options
    body = {"appearance": {"filter": "sepia"}, "layer_order": ["land", "ocean"]}
    options = render_studio_options(body)
    assert options["appearance"] == body["appearance"]
    assert options["layer_order"] == body["layer_order"]


def test_symbol_density_selects_real_places_and_reports_omissions():
    from types import SimpleNamespace
    rows = [{"name": f"Town {i}", "row": (i // 20) * 10 + 10,
             "col": (i % 20) * 16 + 10, "suitability": i / 200} for i in range(200)]
    source = SimpleNamespace(columns=360, rows=180, summary={"towns": rows})
    sparse, omitted = cart.settlement_records(source, 1000, density=.25)
    dense, _ = cart.settlement_records(source, 1000, density=2)
    assert len(sparse) == 25
    assert omitted == 175
    assert len(dense) > len(sparse)
    assert sparse[0]["name"] == 'Town 199'
    assert all((row['row'], row['column']) in {(x['row'], x['col']) for x in rows} for row in dense)


def test_zero_halo_and_legacy_river_width_change_the_actual_export(world):
    source = rs.Source(world)
    tile = rs.tile_grid(512)[0]
    original = rs.plan(world, resolution=512, layers=['labels', 'rivers'])
    styled = rs.plan(world, resolution=512, layers=['labels', 'rivers'], appearance={
        'layer_styles': {'labels': {'halo_width': 0}, 'rivers': {'width': 3}}})
    for layer in ('labels', 'rivers'):
        assert not np.array_equal(rs.render_tile(source, original, layer, tile), rs.render_tile(source, styled, layer, tile))


@pytest.fixture
def author_features(world, tmp_path):
    import shutil
    root = tmp_path / "authored-world"
    shutil.copytree(world, root)
    root.joinpath('world_features.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [[-120, 30], [-30, 10], [50, -30]]},
         'properties': {'id': 'road-1', 'name': 'King road', 'type': 'road'}},
        {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [[170, 10], [179, 0], [-179, -2], [-160, -10]]},
         'properties': {'id': 'sea-1', 'name': 'Eastern passage', 'type': 'sea lane'}},
    ]}))
    root.joinpath('overrides.json').write_text(json.dumps({'custom_pois': [
        {'id': 'pin-1', 'name': 'Ruined watchtower', 'lat': 2, 'lon': -2},
        {'id': 'pin-2', 'name': 'Seam tower', 'lat': 0, 'lon': 179.9},
    ]}))
    return str(root)


@pytest.mark.parametrize('layer', ['roads', 'sea_lanes', 'landmarks', 'captions', 'compass', 'scale_bar'])
def test_authored_composition_is_identical_across_tiles(author_features, layer):
    appearance = {'page_labels': [{'text': 'The <Northern> Kingdoms', 'x': 50, 'y': 50, 'size': 2}],
        'layer_styles': {layer: {'x': 50, 'y': 50, 'size': 2, 'width': 2, 'font': 'italic', 'symbol': 'star'}}}
    source = rs.Source(author_features)
    plan = rs.plan(author_features, resolution=512, layers=[layer], appearance=appearance)
    assert plan['layers'][0]['available']
    whole = rs.render_tile(source, plan, layer, rs.tile_grid(512, 512)[0])
    tiled = np.zeros_like(whole)
    cache = {}
    for tile in rs.tile_grid(512, 128):
        pixels = rs.render_tile(source, plan, layer, tile, cache=cache)
        tiled[tile['y']:tile['y']+tile['height'], tile['x']:tile['x']+tile['width']] = pixels
    assert np.array_equal(whole, tiled)
    assert whole[..., 3].max() > 0
    if layer == 'sea_lanes':
        # The saved path crosses the seam; it must never draw across the middle.
        assert not whole[:, 128:384, 3].any()


def test_missing_saved_features_are_reported(world):
    plan = rs.plan(world, resolution=256, layers=['roads', 'sea_lanes', 'landmarks', 'captions'])
    assert len(plan['empty_layers']) == 4


@pytest.mark.parametrize('appearance', [
    {'page_labels': [{'text': '<script>ordinary text</script>', 'x': -1}]},
    {'page_labels': [{'text': 'a' * 161}]}, {'page_labels': [{'text': '  '}]},
    {'page_labels': [{'text': 'line\nbreak'}]}, {'page_labels': [{'text': 'x', 'size': 0}]},
    {'page_labels': [{'text': 'x'}] * 51}, {'page_labels': {}},
    {'layer_styles': {'labels': {'font': '../../font.ttf'}}},
    {'layer_styles': {'landmarks': {'symbol': '<svg>'}}},
    {'layer_styles': {'compass': {'x': float('inf')}}},
])
def test_composition_annotations_are_bounded(world, appearance):
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, appearance=appearance)


def test_typography_symbols_and_positions_change_pixels(world):
    source = rs.Source(world)
    tile = rs.tile_grid(512)[0]
    for layer, styles in [('labels', [{'font': font} for font in cart.FONTS]),
                          ('settlements', [{'symbol': symbol, 'size': 3} for symbol in cart.SYMBOLS[1:]]),
                          ('compass', [{'x': 20, 'y': 30}, {'x': 70, 'y': 70}]),
                          ('scale_bar', [{'x': 20, 'y': 30}, {'x': 60, 'y': 70}])]:
        hashes = set()
        for style in styles:
            plan = rs.plan(world, resolution=512, layers=[layer], appearance={'layer_styles': {layer: style}})
            pixels = rs.render_tile(source, plan, layer, tile)
            hashes.add(hashlib.sha256(pixels.tobytes()).digest())
        assert len(hashes) == len(styles), layer


def test_caption_manifest_roundtrip_preserves_literal_text_and_world(author_features, tmp_path):
    root = Path(author_features)
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    appearance = {'page_labels': [{'text': 'The <Kingdoms> & Isles', 'x': 35, 'y': 21, 'size': 1.8}],
        'layer_styles': {'captions': {'font': 'display', 'halo_color': '#203040', 'color': '#ffffff'}}}
    layers = ['ocean', 'land', 'roads', 'sea_lanes', 'landmarks', 'captions']
    first = rs.render(author_features, str(tmp_path/'first'), resolution=512, layers=layers, appearance=appearance)
    second = rs.render(author_features, str(tmp_path/'second'), resolution=512, layers=first['composite_order'], appearance=first['appearance'])
    assert first['appearance']['page_labels'][0]['text'] == 'The <Kingdoms> & Isles'
    assert np.array_equal(np.asarray(rs.flatten(first, str(tmp_path/'first'))), np.asarray(rs.flatten(second, str(tmp_path/'second'))))
    assert all(root.joinpath(name).read_bytes() == data for name, data in before.items())


def test_invalid_route_points_split_paths_instead_of_creating_connections():
    from types import SimpleNamespace
    source = SimpleNamespace(cartography_lore={'features': [], 'routes': [
        {'category': 'roads', 'segments': [[[0, 0], [1, 1], [float('nan'), 2], [3, 3], [4, 4]]]},
        {'category': 'roads', 'segments': [[[0, 0], [1, 100]]]},
    ]})
    routes = cart.lore_records(source, 'roads')
    assert len(routes) == 1
    assert routes[0]['segments'] == [[[0, 0], [1, 1]], [[3, 3], [4, 4]]]


def test_a_colour_for_shaded_artwork_recolours_it_rather_than_flattening_it():
    """A mountain stamp's shading, snow and ink lines survive a chosen colour:
    each pixel keeps its lightness and takes the colour's hue."""
    from world import cartography
    pixels = np.zeros((1, 4, 4), dtype=np.uint8)
    pixels[0, :, :3] = [[20, 20, 20], [110, 100, 90], [180, 170, 160], [255, 255, 255]]
    pixels[..., 3] = 255
    plan = {"appearance": {"layer_styles": {"mountains": {"color": "#7a4a2a"},
                                            "coastline": {"color": "#7a4a2a"}}}}
    tinted = cartography.finish_layer(pixels, plan, "mountains")
    lightness = tinted[0, :, :3].astype(int).sum(axis=-1)
    assert list(lightness) == sorted(lightness) and len(set(lightness)) == 4
    assert tuple(tinted[0, 3, :3]) == (255, 255, 255), "snow stays white"
    middle = tinted[0, 1, :3].astype(int)
    assert middle[0] > middle[1] > middle[2], "the body takes the chosen brown's hue"
    # An ink layer is still drawn in the chosen colour outright.
    inked = cartography.finish_layer(pixels, plan, "coastline")
    assert {tuple(px) for px in inked[0, :, :3]} == {(0x7a, 0x4a, 0x2a)}
