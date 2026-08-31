"""Typed HTTP-boundary contracts for the Create catalog route family."""

from __future__ import annotations

from pathlib import Path

from studio_routes import create
from studio_routes.parsers import JsonResponse


ROOT = Path(__file__).resolve().parents[1]


def test_workflow_catalog_only_resolves_when_an_answer_is_present(monkeypatch):
    calls = []
    monkeypatch.setattr(
        create, "workflow_catalog",
        lambda: {"paths": [{"id": "generate"}], "purposes": []})
    monkeypatch.setattr(
        create, "resolve_workflow",
        lambda path, purpose: calls.append((path, purpose)) or {
            "path": {"id": path}, "purpose": {"id": purpose},
        })

    catalog = create.get_workflows({})
    assert catalog == JsonResponse({
        "paths": [{"id": "generate"}], "purposes": [],
    })
    assert calls == []

    resolved = create.get_workflows({
        "path": ["import", "ignored"], "purpose": ["writing"],
    })
    assert resolved.body["resolved"] == {
        "path": {"id": "import"}, "purpose": {"id": "writing"},
    }
    assert calls == [("import", "writing")]


def test_catalog_adapters_preserve_their_existing_response_envelopes(monkeypatch):
    monkeypatch.setattr(
        create, "planet_catalog", lambda: {"classes": ["terrestrial"]})
    monkeypatch.setattr(create, "list_presets", lambda: [{"id": "balanced"}])
    monkeypatch.setattr(
        create, "list_starter_briefs", lambda: [{"id": "inner_sea"}])

    assert create.get_planet_classes() == JsonResponse({
        "classes": ["terrestrial"],
    })
    assert create.get_presets() == JsonResponse({
        "presets": [{"id": "balanced"}],
    })
    assert create.get_briefs() == JsonResponse({
        "briefs": [{"id": "inner_sea"}],
    })


def test_planet_resolution_keeps_defaults_string_coercion_and_service_output(
        monkeypatch):
    calls = []

    def resolve(profile, geography):
        calls.append((profile, geography))
        return {"planet_profile": profile, "geography": geography}

    monkeypatch.setattr(create, "resolve_planet", resolve)
    defaults = create.post_planet_class_resolution({})
    explicit = create.post_planet_class_resolution({
        "planet_profile": 7, "geography": "archipelago",
    })
    assert defaults == JsonResponse({
        "planet_profile": "earthlike", "geography": "balanced",
    })
    assert explicit == JsonResponse({
        "planet_profile": "7", "geography": "archipelago",
    })
    assert calls == [
        ("earthlike", "balanced"), ("7", "archipelago"),
    ]


def test_planet_resolution_preserves_value_error_as_a_400(monkeypatch):
    def fail(_profile, _geography):
        raise ValueError("That planet profile is not supported")

    monkeypatch.setattr(create, "resolve_planet", fail)
    assert create.post_planet_class_resolution({
        "planet_profile": "gas_giant",
    }) == JsonResponse({
        "error": "That planet profile is not supported",
    }, 400)


def test_compatibility_dispatchers_only_delegate_and_serialize_this_family():
    source = (ROOT / "studio.py").read_text(encoding="utf-8")
    for marker, call in (
        ('elif path == "/api/workflows"', "get_workflows(query)"),
        ('elif path == "/api/planet-classes"', "get_planet_classes()"),
        ('elif path == "/api/presets"', "get_create_presets()"),
        ('elif path == "/api/briefs"', "get_create_briefs()"),
    ):
        start = source.index(marker)
        next_route = source.index("elif path ==", start + len(marker))
        route = source[start:next_route]
        assert call in route
        assert route.count("response.body, response.status") == 1
        assert "workflow_catalog" not in route
        assert "list_presets" not in route

    post_start = source.index(
        'elif path == "/api/planet-classes/resolve"',
        source.index("def _dispatch_post"))
    post_end = source.index(
        'elif path == "/api/tectonic-director/preflight"', post_start)
    post_family = source[post_start:post_end]
    assert "post_planet_class_resolution(body)" in post_family
    assert "response.body, response.status" in post_family
    assert "resolve_planet" not in post_family
