"""Saved terrain can become bounded, editable native vector artwork."""

import hashlib
from pathlib import Path

import pytest

from studio_routes.world_actions import post_render_studio_editable_terrain
from world import cartography, editable_terrain, map_objects, render_studio
from test_render_studio import world


def test_saved_relief_and_biomes_create_varied_editable_vectors(world):
    archive = Path(world) / "world_data.npz"
    before = hashlib.sha256(archive.read_bytes()).digest()

    result = editable_terrain.generate(
        world, mode="both", amount="balanced",
        appearance={"layer_styles": {
            "mountains": {"size": 1.1, "density": 1.1},
            "forests": {"size": 1.0, "density": 1.0},
        }})

    assert result["source"].startswith("Saved elevation and prominence")
    assert 20 < len(result["objects"]) <= editable_terrain.AMOUNTS["balanced"]
    assert result["target"] == len(result["objects"])
    assert result["layer"]["name"] == "Editable terrain"
    assert result["disable_layers"] == ["mountains", "forests"]
    kinds = {item["kind"] for item in result["objects"]}
    assert kinds & {"mountain", "hill", "volcano"}
    assert kinds & {"tree", "broadleaf_tree", "palm_tree", "dead_tree", "marsh_reeds"}
    assert len({item["id"] for item in result["objects"]}) == len(result["objects"])
    assert all(0 <= item["x"] <= 100 and 0 <= item["y"] <= 100
               and .25 <= item["size"] <= 100 for item in result["objects"])
    cleaned = map_objects.clean_objects(result["objects"])
    map_objects.clean_layers(
        [map_objects.LAYER_DEFAULT, result["layer"]], cleaned)
    assert hashlib.sha256(archive.read_bytes()).digest() == before
    assert editable_terrain.generate(
        world, mode="both", amount="balanced")["objects"] == \
        editable_terrain.generate(
            world, mode="both", amount="balanced")["objects"]


def test_conversion_is_nested_repeat_safe_and_respects_object_capacity(world):
    light = editable_terrain.generate(world, mode="forests", amount="light")
    appearance = cartography.clean_appearance({
        "objects": light["objects"],
        "object_layers": [map_objects.LAYER_DEFAULT, light["layer"]],
    }, render_studio.LAYER_IDS)
    repeated = editable_terrain.generate(
        world, mode="forests", amount="light", appearance=appearance)
    assert repeated["objects"] == []
    assert repeated["already_present"] == light["target"]
    assert repeated["layer_created"] is False

    richer = editable_terrain.generate(
        world, mode="forests", amount="rich", appearance=appearance)
    assert richer["objects"]
    assert {item["id"] for item in richer["objects"]}.isdisjoint(
        {item["id"] for item in light["objects"]})
    assert len(richer["objects"]) <= map_objects.MAX_OBJECTS - len(light["objects"])
    assert richer["layer"]["id"] == light["layer"]["id"]


@pytest.mark.parametrize("mode,amount", [
    ("rivers", "light"), ("both", "unlimited"),
])
def test_conversion_rejects_unbounded_or_unknown_choices(world, mode, amount):
    with pytest.raises(ValueError):
        editable_terrain.generate(world, mode=mode, amount=amount)


def test_editable_terrain_route_is_read_only_and_maps_errors(world, monkeypatch):
    expected = {"version": 1, "objects": []}
    monkeypatch.setattr(editable_terrain, "generate", lambda *args, **kwargs: expected)
    response = post_render_studio_editable_terrain(
        "world", world, {"mode": "both", "amount": "light"}, {})
    assert response.status == 200 and response.body == expected

    monkeypatch.setattr(
        editable_terrain, "generate",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("bad terrain")))
    response = post_render_studio_editable_terrain(
        "world", world, {"mode": "both", "amount": "light"}, {})
    assert response.status == 400 and response.body == {"error": "bad terrain"}
