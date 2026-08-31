"""Typed HTTP-boundary contracts for the Advanced Settings route family."""

from __future__ import annotations

from pathlib import Path

import pytest

from studio_routes import settings
from studio_routes.parsers import (
    JsonResponse,
    RequestValidationError,
    error_text,
    optional_object_or_none,
)


ROOT = Path(__file__).resolve().parents[1]


def _settings_services(monkeypatch):
    calls = []
    fake_config = object()
    monkeypatch.setattr(
        settings, "_preset_config",
        lambda preset: calls.append(("preset", preset)) or fake_config)
    monkeypatch.setattr(
        settings, "config_schema",
        lambda config: calls.append(("schema", config)) or [{"id": "planet"}])

    def describe(config, values=None):
        calls.append(("describe", config, values))
        return {"groups": [{"id": "planet"}]}

    monkeypatch.setattr(settings, "describe_settings", describe)
    monkeypatch.setattr(
        settings, "previewable",
        lambda: calls.append(("previewable",)) or ["radius_km"])
    return calls, fake_config


def test_nullable_object_validator_preserves_absence_and_error_copy():
    assert optional_object_or_none(
        {}, "values", label="Settings values") is None
    values = {"rain": 2}
    assert optional_object_or_none(
        {"values": values}, "values", label="Settings values") is values
    with pytest.raises(RequestValidationError) as failure:
        optional_object_or_none(
            {"values": []}, "values", label="Settings values")
    assert failure.value.response() == JsonResponse(
        {"error": "Settings values must be an object"}, 400)
    assert error_text(KeyError("Unknown setting")) == "Unknown setting"
    assert error_text(KeyError()) == ""


def test_config_adapter_resolves_one_preset_and_publishes_its_schema(
        monkeypatch):
    calls, fake_config = _settings_services(monkeypatch)
    response = settings.get_config({"preset": ["islands", "ignored"]})
    assert response == JsonResponse({
        "groups": [{"id": "planet"}], "preset": "islands",
    })
    assert calls == [("preset", "islands"), ("schema", fake_config)]


def test_help_get_and_post_share_metadata_but_preserve_absent_values(
        monkeypatch):
    calls, fake_config = _settings_services(monkeypatch)
    get_response = settings.get_settings_help({"preset": ["ice_age"]})
    post_absent = settings.post_settings_help({"preset": "ice_age"})
    values = {"glaciation_enabled": False}
    post_values = settings.post_settings_help({
        "preset": "ice_age", "values": values,
    })

    expected = JsonResponse({
        "groups": [{"id": "planet"}],
        "preset": "ice_age",
        "previewable": ["radius_km"],
    })
    assert get_response == expected
    assert post_absent == expected
    assert post_values == expected
    assert calls.count(("describe", fake_config, None)) == 2
    assert ("describe", fake_config, values) in calls


def test_help_post_refuses_a_non_object_before_resolving_a_preset(monkeypatch):
    calls, _fake_config = _settings_services(monkeypatch)
    response = settings.post_settings_help({
        "preset": "balanced", "values": ["not", "an", "object"],
    })
    assert response == JsonResponse(
        {"error": "Settings values must be an object"}, 400)
    assert calls == []


@pytest.mark.parametrize(("raw", "expected"), [
    ("3.5", 3.5),
    ("scientific", "scientific"),
    (None, None),
])
def test_preview_adapter_preserves_numeric_string_and_absent_values(
        monkeypatch, raw, expected):
    calls, fake_config = _settings_services(monkeypatch)

    def preview(field, value, config):
        calls.append(("preview", field, value, config))
        return {"field": field, "value": value}

    monkeypatch.setattr(settings, "preview_setting", preview)
    query = {"field": ["radius_km"], "preset": ["balanced"]}
    if raw is not None:
        query["value"] = [raw]
    response = settings.get_setting_preview(query)
    assert response == JsonResponse({"field": "radius_km", "value": expected})
    assert ("preview", "radius_km", expected, fake_config) in calls


@pytest.mark.parametrize(("error", "status", "message"), [
    (KeyError("No preview for field"), 404, "No preview for field"),
    (ValueError("Value is outside the model"), 400,
     "Value is outside the model"),
    (TypeError("Value has the wrong type"), 400,
     "Value has the wrong type"),
])
def test_preview_adapter_turns_expected_service_failures_into_stable_json(
        monkeypatch, error, status, message):
    _calls, _fake_config = _settings_services(monkeypatch)

    def fail(*_args):
        raise error

    monkeypatch.setattr(settings, "preview_setting", fail)
    assert settings.get_setting_preview({"field": ["unknown"]}) == JsonResponse(
        {"error": message}, status)


def test_compatibility_dispatchers_only_delegate_and_serialize_this_family():
    source = (ROOT / "studio.py").read_text(encoding="utf-8")
    get_start = source.index('elif path == "/api/config"')
    get_end = source.index('elif path == "/api/creation-checklist"', get_start)
    get_family = source[get_start:get_end]
    for call in (
        "get_settings_config(query)",
        "get_settings_help(query)",
        "get_setting_preview(query)",
    ):
        assert call in get_family
    assert "config_schema" not in get_family
    assert "preview_setting" not in get_family
    assert get_family.count("response.body, response.status") == 3

    post_start = source.index(
        'elif path == "/api/settings-help"', source.index("def _dispatch_post"))
    post_end = source.index(
        'elif path == "/api/import-workshop/inspect"', post_start)
    post_family = source[post_start:post_end]
    assert "post_settings_help(body)" in post_family
    assert "response.body, response.status" in post_family
    assert "isinstance" not in post_family
