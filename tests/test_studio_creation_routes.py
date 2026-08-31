"""Typed HTTP-boundary contracts for the Creation checklist route family."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

import studio
from studio_routes import creation
from studio_routes.parsers import (
    JsonResponse,
    RequestValidationError,
    optional_list,
    optional_object,
    query_flag,
    query_value,
)


ROOT = Path(__file__).resolve().parents[1]


def _capture_services(monkeypatch):
    captured = {}
    fake_config = object()
    monkeypatch.setattr(
        creation, "_preset_config",
        lambda preset: captured.setdefault("preset", (preset, fake_config))[1])
    monkeypatch.setattr(
        creation, "studio_grid",
        lambda config, quick: (720, 360) if quick else (1440, 720))
    monkeypatch.setattr(creation, "load_build_history", lambda: [
        {"seconds": 90, "width": 720, "height": 360},
    ])
    monkeypatch.setattr(creation, "worlds_dir", lambda: "/atlas/worlds")

    def plan(**kwargs):
        captured["plan"] = kwargs
        return {"steps": [], "received": True}

    monkeypatch.setattr(creation, "checklist_plan", plan)
    return captured, fake_config


def test_shared_query_parsers_keep_the_compatibility_spellings():
    query = {"first": ["one", "two"], "yes": ["YES"], "no": ["off"],
             "flag": [""], "unknown": ["perhaps"]}
    assert query_value(query, "first") == "one"
    assert query_value(query, "missing", "fallback") == "fallback"
    assert query_flag(query, "yes") is True
    assert query_flag(query, "no", default=True) is False
    assert query_flag(query, "flag") is True
    assert query_flag(query, "unknown", default=True) is True
    assert query_flag(query, "unknown", default=False) is False
    assert studio._query_flag(query, "yes") is True


def test_shared_body_validators_return_typed_values_and_stable_errors():
    assert optional_object({}, "values", label="Settings values") == {}
    assert optional_object({"values": {"rain": 2}}, "values",
                           label="Settings values") == {"rain": 2}
    assert optional_list({}, "visited", label="Visited steps") == []
    assert optional_list({"visited": ["physical"]}, "visited",
                         label="Visited steps") == ["physical"]

    with pytest.raises(RequestValidationError) as object_error:
        optional_object({"values": []}, "values", label="Settings values")
    assert object_error.value.response() == JsonResponse(
        {"error": "Settings values must be an object"}, 400)
    with pytest.raises(RequestValidationError) as list_error:
        optional_list({"visited": {}}, "visited", label="Visited steps")
    assert list_error.value.response().body == {
        "error": "Visited steps must be a list",
    }

    response = JsonResponse({"ok": True})
    with pytest.raises(FrozenInstanceError):
        response.status = 201


def test_get_adapter_resolves_query_choices_into_the_real_service_contract(
        monkeypatch):
    captured, fake_config = _capture_services(monkeypatch)
    response = creation.get_creation_checklist({
        "path": ["history"], "purpose": ["writing"],
        "preset": ["ice_age"], "quick": ["1"], "atlas": ["false"],
    })

    assert response == JsonResponse({"steps": [], "received": True})
    assert captured["preset"] == ("ice_age", fake_config)
    assert captured["plan"] == {
        "path_id": "history",
        "purpose_id": "writing",
        "preset_config": fake_config,
        "quick": True,
        "atlas": False,
        "history": [{"seconds": 90, "width": 720, "height": 360}],
        "width": 720,
        "height": 360,
        "storage_path": "/atlas/worlds",
    }


@pytest.mark.parametrize(("body", "message"), [
    ({"values": []}, "Settings values must be an object"),
    ({"visited": {}}, "Visited steps must be a list"),
    ({"atlas_options": []}, "Atlas options must be an object"),
])
def test_post_adapter_rejects_each_wrong_container_without_calling_service(
        monkeypatch, body, message):
    called = False

    def plan(**_kwargs):
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr(creation, "checklist_plan", plan)
    assert creation.post_creation_checklist(body) == JsonResponse(
        {"error": message}, 400)
    assert called is False


def test_post_adapter_coerces_identifiers_but_preserves_authored_values(
        monkeypatch):
    captured, fake_config = _capture_services(monkeypatch)
    values = {"n_plates": 17, "nested": {"kept": True}}
    response = creation.post_creation_checklist({
        "path": 7,
        "purpose": "game",
        "preset": "balanced",
        "values": values,
        "quick": True,
        "atlas": 1,
        "atlas_options": {"quality": "draft"},
        "visited": ["physical", 4],
    })

    assert response.status == 200
    assert captured["preset"] == ("balanced", fake_config)
    assert captured["plan"] == {
        "path_id": "7",
        "purpose_id": "game",
        "values": values,
        "preset_config": fake_config,
        "quick": True,
        "atlas": True,
        "atlas_options": {"quality": "draft"},
        "history": [{"seconds": 90, "width": 720, "height": 360}],
        "visited": ["physical", "4"],
        "width": 720,
        "height": 360,
        "storage_path": "/atlas/worlds",
    }


def test_compatibility_dispatchers_only_delegate_and_serialize_this_family():
    source = (ROOT / "studio.py").read_text(encoding="utf-8")
    get_block = source[source.index('elif path == "/api/creation-checklist"'):]
    get_block = get_block[:get_block.index(
        'elif path == "/api/generate/active"')]
    assert "get_creation_checklist(query)" in get_block
    assert "response.body, response.status" in get_block
    assert "checklist_plan" not in get_block

    post_start = source.index(
        'elif path == "/api/creation-checklist"', source.index(get_block) + 1)
    post_block = source[post_start:]
    post_block = post_block[:post_block.index('elif path == "/api/settings-help"')]
    assert "post_creation_checklist(body)" in post_block
    assert "response.body, response.status" in post_block
    assert "isinstance" not in post_block
    assert "checklist_plan" not in post_block
