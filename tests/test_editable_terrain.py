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

    assert result["source"].startswith("Saved elevation and local relief")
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


def _copy_at_revision(world, tmp_path, revision):
    import json
    import shutil
    copy = tmp_path / "world"
    shutil.copytree(world, copy)
    (copy / "world.json").write_text(json.dumps({"active_revision": revision}), encoding="utf-8")
    return copy


def _set_revision(copy, revision):
    import json
    (copy / "world.json").write_text(json.dumps({"active_revision": revision}), encoding="utf-8")


def test_each_vector_remembers_the_world_it_was_made_from(world, tmp_path):
    copy = _copy_at_revision(world, tmp_path, "r0003")
    made = editable_terrain.generate(str(copy), mode="both", amount="light")
    assert made["objects"]
    for item in made["objects"]:
        assert editable_terrain.parse_origin(item["origin"]) == {
            "revision": "r0003", "mode": "both", "amount": "light",
            "fingerprint": editable_terrain.shape_fingerprint(item)}
    # The Studio's own normalisation leaves the fingerprint as it was made.
    for item in map_objects.clean_objects(made["objects"]):
        assert (editable_terrain.shape_fingerprint(item)
                == editable_terrain.parse_origin(item["origin"])["fingerprint"])
    with pytest.raises(ValueError):
        map_objects.clean_objects([dict(made["objects"][0], origin="made by hand")])


def test_a_rebuilt_world_moves_only_the_vectors_the_author_left_alone(world, tmp_path):
    copy = _copy_at_revision(world, tmp_path, "r0003")
    made = editable_terrain.generate(str(copy), mode="both", amount="light")
    objects = [dict(item) for item in made["objects"]]
    objects[0]["x"] = min(100.0, objects[0]["x"] + 5)  # the author moved one
    appearance = cartography.clean_appearance({
        "objects": objects, "object_layers": [map_objects.LAYER_DEFAULT, made["layer"]],
    }, render_studio.LAYER_IDS)

    current = editable_terrain.refresh(str(copy), appearance=appearance)
    assert current["remove"] == [] and current["objects"] == []
    assert current["up_to_date"] == len(objects)

    _set_revision(copy, "r0004")
    rebuilt = editable_terrain.refresh(str(copy), appearance=appearance)
    assert rebuilt["edited_kept"] == 1
    # The moved vector joins r0004 as it is, still recognisably changed.
    retagged = editable_terrain.parse_origin(rebuilt["retag"][objects[0]["id"]])
    assert retagged["revision"] == "r0004"
    assert retagged["fingerprint"] != editable_terrain.shape_fingerprint(objects[0])
    assert set(rebuilt["remove"]) == {item["id"] for item in objects[1:]}
    # The ground did not change here, so the same vectors return, now of r0004;
    # the moved one is not duplicated.
    assert {item["id"] for item in rebuilt["objects"]} == {item["id"] for item in objects[1:]}
    assert all(editable_terrain.parse_origin(item["origin"])["revision"] == "r0004"
               for item in rebuilt["objects"])

    locked = cartography.clean_appearance({
        "objects": objects,
        "object_layers": [map_objects.LAYER_DEFAULT, dict(made["layer"], locked=True)],
    }, render_studio.LAYER_IDS)
    held = editable_terrain.refresh(str(copy), appearance=locked)
    assert held["remove"] == [] and held["held"] == len(objects) - 1
