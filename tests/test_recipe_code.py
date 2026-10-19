"""Sharing codes reuse the recipe validator and cannot smuggle a foundation."""
import base64
import hashlib
import json
import zlib

import pytest

from studio_routes.create import post_recipe_code_decode, post_recipe_code_encode
from world import recipe_code
from world.build_stamp import current_stamp
from world.world_recipe import normalise_recipe


def _recipe(**changes):
    return {"kind": "cartovox-world-recipe", "schema_version": 1,
            "seed": 4471, "preset": "inland_sea", "world_name": "Ashford",
            "tier": "quick", "memory_profile": "low_memory", "atlas": False,
            "overrides": {"relief_scale": 1.3, "n_cradles": 6},
            "brief": {"thesis": "A warm inner sea binds rival shores.",
                      "topology": {"archetype": "inland_sea"},
                      "climate": {"temperature": "warm"}},
            "nation_brief": {"realms": [{"id": "realm_1", "name": "Ashford",
                              "homeland": {"lat": 12.5, "lon": -30, "radius_km": 600}}]},
            "tectonic_intent": {"plates": [
                {"id": "plate_a", "name": "Ash", "lat": 10, "lon": 20},
                {"id": "plate_b", "name": "Bay", "lat": -10, "lon": 60}],
                "margins": [{"id": "m1", "between": ["plate_a", "plate_b"], "kind": "converge"}]},
            **changes}


def _packed(payload):
    packed = zlib.compress(payload)
    token = base64.urlsafe_b64encode(packed).rstrip(b"=").decode()
    return f"CVX1.{token}.{hashlib.sha256(packed).hexdigest()[:16]}"


def _envelope(**changes):
    return {"schema_version": 1, "generator": current_stamp(),
            "recipe": _recipe(), **changes}


def test_round_trip_preserves_all_checked_procedural_inputs_and_is_compact():
    raw = _recipe()
    expected = normalise_recipe(raw)
    assert expected["notes"] == []
    encoded = recipe_code.encode(raw)
    assert len(encoded["code"]) < len(json.dumps(expected["recipe"]))
    result = recipe_code.decode(" \n" + encoded["code"] + "\n")
    assert result["recipe"] == expected["recipe"]
    assert result["summary"] == expected["summary"]
    assert result["notes"] == []
    assert result["generator"] == current_stamp()
    assert result["recipe"]["overrides"] == {"relief_scale": 1.3, "n_cradles": 6}
    assert recipe_code.encode(raw)["code"] == encoded["code"]


@pytest.mark.parametrize("changes, reason", [
    ({"terrain_import": {"data_url": "data:image/png;base64,AAA="}}, "recipe file"),
    ({"terrain_import": {"interpretation": {"kind": "heightfield"}}}, "recipe file"),
    ({"geologic_history_id": "history_1"}, "project backup"),
    ({"notes": ["The foundation was too large to carry."]}, "notes"),
    ({"seed": None}, "seed"),
    ({"schema_version": 99}, "schema"),
    ({"overrides": {"out_dir": "/tmp/foreign", "terrain_heightmap_path": "/etc/passwd"}}, "Review"),
])
def test_encode_never_silently_drops_unportable_or_invalid_inputs(changes, reason):
    with pytest.raises(ValueError, match=reason):
        recipe_code.encode(_recipe(**changes))


def test_large_authored_recipe_uses_file_workflow(monkeypatch):
    monkeypatch.setattr(recipe_code, "MAX_RECIPE_JSON_BYTES", 200)
    with pytest.raises(ValueError, match="recipe file"):
        recipe_code.encode(_recipe())
    monkeypatch.setattr(recipe_code, "MAX_RECIPE_JSON_BYTES", 65536)
    monkeypatch.setattr(recipe_code, "MAX_CODE_CHARS", 100)
    with pytest.raises(ValueError, match="recipe file"):
        recipe_code.encode(_recipe())


def test_corruption_truncation_and_unknown_transport_version_are_explained():
    code = recipe_code.encode(_recipe())["code"]
    damaged = code[:-1] + ("0" if code[-1] != "0" else "1")
    for candidate in (damaged, code[:-6], "CVX1.%$.1234567890abcdef", "hello"):
        response = post_recipe_code_decode({"code": candidate})
        assert response.status == 422
        assert response.body["error"]
    with pytest.raises(ValueError, match="unsupported"):
        recipe_code.decode(code.replace("CVX1.", "CVX9.", 1))


@pytest.mark.parametrize("candidate", [None, {}, "x" * (recipe_code.MAX_CODE_CHARS + 1)])
def test_code_input_type_and_size_are_bounded(candidate):
    with pytest.raises(ValueError, match="at most"):
        recipe_code.decode(candidate)


def test_small_compressed_payload_cannot_expand_without_bound():
    code = _packed(b" " * (recipe_code.MAX_RECIPE_JSON_BYTES * 20))
    assert len(code) < recipe_code.MAX_CODE_CHARS
    with pytest.raises(ValueError, match="size limit"):
        recipe_code.decode(code)


def test_trailing_compressed_stream_and_malformed_json_are_rejected():
    code = _packed(b"{broken")
    with pytest.raises(ValueError, match="could not be read"):
        recipe_code.decode(code)
    packed = zlib.compress(json.dumps(_envelope()).encode()) + b"extra stream"
    token = base64.urlsafe_b64encode(packed).rstrip(b"=").decode()
    code = f"CVX1.{token}.{hashlib.sha256(packed).hexdigest()[:16]}"
    with pytest.raises(ValueError, match="damaged"):
        recipe_code.decode(code)


@pytest.mark.parametrize("changes, reason", [
    ({"schema_version": 3}, "schema"),
    ({"generator": {"app_version": "unknown", "generator_epoch": True}}, "generator version"),
    ({"recipe": _recipe(terrain_import={"data_url": "file:///etc/passwd"})}, "recipe file"),
    ({"recipe": _recipe(schema_version=999)}, "schema"),
])
def test_payload_is_checked_even_when_its_checksum_matches(changes, reason):
    with pytest.raises(ValueError, match=reason):
        recipe_code.decode(_packed(json.dumps(_envelope(**changes)).encode()))


def test_decode_reuses_normaliser_and_explains_foreign_generator():
    stamp = dict(current_stamp(), generator_epoch=1, app_version="0.1")
    payload = _envelope(generator=stamp, recipe=_recipe(overrides={
        "relief_scale": 1.4, "out_dir": "/tmp/foreign", "terrain_heightmap_path": "/etc/passwd"}))
    result = recipe_code.decode(_packed(json.dumps(payload).encode()))
    assert result["recipe"]["overrides"] == {"relief_scale": 1.4}
    assert any("different terrain" in note for note in result["notes"])
    assert any("left out" in note for note in result["notes"])


def test_http_adapters_round_trip_without_generating_or_reading_world_paths():
    encoded = post_recipe_code_encode({"recipe": _recipe()})
    assert encoded.status == 200
    decoded = post_recipe_code_decode({"code": encoded.body["code"]})
    assert decoded.status == 200
    assert decoded.body["recipe"]["seed"] == 4471
    rejected = post_recipe_code_encode({"recipe": _recipe(seed=float("inf"))})
    assert rejected.status == 422
