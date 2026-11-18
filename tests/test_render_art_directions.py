"""Coordinated art directions are safe, portable and visibly distinct."""
from copy import deepcopy
import hashlib
from pathlib import Path

from world import cartography as cart, render_studio as rs
from test_render_studio import world


def composed_appearance(direction, context="world"):
    """Merge a catalog patch the same way the browser applies it."""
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
        result["layer_styles"][layer] = {
            **result["layer_styles"].get(layer, {}), **deepcopy(style)}
    return cart.clean_appearance(result, rs.LAYER_IDS)


def test_catalog_offers_eight_complete_and_valid_art_directions():
    catalog = rs.catalog()
    assert [item["id"] for item in catalog["art_directions"]] == [
        "adventure", "engraved", "tabletop", "woodcut", "watercolour", "portolan", "admiralty", "night"]
    for direction in catalog["art_directions"]:
        assert len(direction["swatches"]) == 5
        assert direction["label"] and direction["note"] and direction["best_for"]
        assert 0 < direction["object_style"]["width_scale"] <= 2
        for context in ("world", "local"):
            appearance = composed_appearance(direction, context)
            assert appearance["art_direction"] == direction["id"]
            assert 0 <= direction[context]["detail"] <= 1


def test_world_directions_render_distinct_maps_without_changing_world(world, tmp_path):
    source = Path(world) / "world_data.npz"
    before = hashlib.sha256(source.read_bytes()).digest()
    hashes = set()
    layers = ["ocean", "land", "relief", "lakes", "rivers", "coastline",
              "contours", "settlements", "labels", "scale_bar", "compass",
              "vignette"]
    for direction in cart.ART_DIRECTIONS:
        output = tmp_path / direction["id"]
        appearance = composed_appearance(direction)
        manifest = rs.render(
            world, str(output), resolution=512, base="full", layers=layers,
            detail=direction["world"]["detail"], appearance=appearance)
        pixels = rs.flatten(manifest, str(output))
        hashes.add(hashlib.sha256(pixels.tobytes()).digest())
        assert manifest["appearance"]["art_direction"] == direction["id"]
        assert manifest["detail"] == direction["world"]["detail"]
    assert len(hashes) == len(cart.ART_DIRECTIONS)
    assert hashlib.sha256(source.read_bytes()).digest() == before


def test_unknown_art_direction_is_rejected_and_old_appearance_defaults_to_custom():
    assert cart.clean_appearance({}, rs.LAYER_IDS)["art_direction"] == "custom"
    try:
        cart.clean_appearance({"art_direction": "untrusted"}, rs.LAYER_IDS)
    except ValueError as error:
        assert "unknown art direction" in str(error)
    else:  # pragma: no cover - protects the public import contract
        raise AssertionError("unknown art direction was accepted")
