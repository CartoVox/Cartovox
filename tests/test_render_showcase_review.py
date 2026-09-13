"""Six matched showcase briefs retain comparable, portable review evidence."""
from copy import deepcopy
import json
from pathlib import Path
import time

import pytest

from world import cartography as cart, render_studio as rs
from test_render_studio import world


def review(brief="continent", direction="adventure", *, version=1):
    value = {
        "version": version,
        "brief": brief,
        "direction": direction,
        "verdict": "needs-work",
        "ratings": {"readability": 4, "coherence": 3, "usefulness": 5},
        "notes": "Reduce forest texture behind the two smallest labels.",
    }
    if version == 2:
        value["correction_area"] = "lettering"
    return value


def test_catalog_defines_six_complete_briefs_without_unknown_layers():
    catalog = rs.catalog()
    briefs = catalog["showcase_briefs"]
    assert [item["id"] for item in briefs] == [
        "continent", "coastal-region", "port-city", "wilderness-camp",
        "tavern", "ruin"]
    assert [item["context"] for item in briefs].count("world") == 2
    assert [item["context"] for item in briefs].count("local") == 4
    assert [item["id"] for item in catalog["showcase_correction_areas"]] == [
        "composition", "artwork", "painting", "lettering", "isometric", "table"]
    assert all(item["label"] and item["note"]
               for item in catalog["showcase_correction_areas"])
    layers = {item["id"] for item in catalog["layers"]}
    for item in briefs:
        assert item["recommended_direction"] in cart.ART_DIRECTION_IDS
        assert item["layers"] and set(item["layers"]) <= layers
        assert len(item["checklist"]) == 3
        assert item["goal"]
        if item["context"] == "local":
            assert item["scene"]["space"] == "local"
            assert item["starter_light"]["name"]


def test_showcase_review_is_bounded_and_part_of_clean_appearance():
    value = review()
    cleaned = cart.clean_appearance({"showcase_review": value}, rs.LAYER_IDS)
    assert cleaned["showcase_review"] == value
    assert cart.clean_appearance({}, rs.LAYER_IDS)["showcase_review"] is None
    bad = [
        {},
        {**value, "version": 2},
        {**value, "brief": "castle"},
        {**value, "direction": "neon"},
        {**value, "verdict": "maybe"},
        {**value, "ratings": {"readability": 4}},
        {**value, "ratings": {**value["ratings"], "coherence": 0}},
        {**value, "ratings": {**value["ratings"], "coherence": 3.5}},
        {**value, "notes": ""},
        {**value, "notes": "x" * 1201},
        {**value, "notes": "bad\x00note"},
        {**value, "extra": True},
    ]
    for invalid in bad:
        with pytest.raises(ValueError):
            cart.clean_appearance({"showcase_review": invalid}, rs.LAYER_IDS)
    assert cart.clean_appearance({"showcase_review": review(version=2)}, rs.LAYER_IDS)[
        "showcase_review"] == review(version=2)
    with pytest.raises(ValueError, match="correction area"):
        cart.clean_appearance({"showcase_review": {
            **review(version=2), "correction_area": "unknown"}}, rs.LAYER_IDS)


def test_version_two_review_names_correction_area_in_bundle_readme(world, tmp_path):
    appearance = deepcopy(cart.DEFAULTS)
    appearance["showcase_review"] = review(version=2)
    output = tmp_path / "review-v2"
    rs.render(world, str(output), resolution=256, base="full",
              layers=["ocean", "land", "coastline"], appearance=appearance)
    readme = (output / "README.txt").read_text(encoding="utf-8")
    assert "Main correction area: Labels and typography" in readme


def test_render_manifest_and_listing_retain_review(world, tmp_path):
    output = tmp_path / "renders" / "reviewed"
    appearance = deepcopy(cart.DEFAULTS)
    appearance["showcase_review"] = review()
    manifest = rs.render(
        world, str(output), resolution=256, base="full",
        layers=["ocean", "land", "rivers", "coastline", "labels"],
        appearance=appearance)
    assert manifest["appearance"]["showcase_review"] == review()
    assert json.loads((output / "render_manifest.json").read_text(
        encoding="utf-8"))["appearance"]["showcase_review"] == review()
    readme = (output / "README.txt").read_text(encoding="utf-8")
    assert "Showcase quality review" in readme
    assert "Continental adventure atlas" in readme
    assert "readability 4/5; coherence 3/5; usefulness 5/5" in readme
    # list_renders reads only completed manifests from the world's render root.
    world_output = Path(world) / "renders" / "showcase-test"
    world_output.mkdir(parents=True, exist_ok=True)
    (world_output / "render_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    time.sleep(.01)
    listed = next(item for item in rs.list_renders(world)
                  if item["name"] == "showcase-test")
    assert listed["showcase_review"] == review()
