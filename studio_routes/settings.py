"""Advanced Settings HTTP adapters.

The configuration, measured-help, and preview modules remain the business
services.  These adapters own the shared route vocabulary and turn expected
preview/validation failures into immutable JSON results.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from world.config import CONFIG, config_schema
from world.presets import get_preset_config
from world.setting_help import describe as describe_settings
from world.setting_preview import preview as preview_setting, previewable

from studio_routes.parsers import (
    JsonResponse,
    QueryParams,
    RequestValidationError,
    error_text,
    optional_object_or_none,
    query_value,
)


def _preset_config(preset: str | None) -> Any:
    return get_preset_config(preset) if preset else CONFIG


def get_config(query: QueryParams) -> JsonResponse:
    """Return the published schema for one real preset."""

    preset = query_value(query, "preset")
    return JsonResponse({
        "groups": config_schema(_preset_config(preset)),
        "preset": preset or "balanced",
    })


def _composed(body: Mapping[str, Any]) -> dict[str, Any]:
    """The land shape, planet and brief a request names, composed.

    The sheet's own preset names the land shape, so a brief that still says
    another one is read as the sheet's.
    """
    from world.composition import compose

    brief = optional_object_or_none(body, "brief", label="World Brief")
    preset_value = body.get("preset") or None
    preset = str(preset_value) if preset_value is not None else None
    profile = body.get("planet_profile")
    profile = profile if isinstance(profile, str) else None
    if brief is not None and preset:
        topology = brief.get("topology")
        topology = topology if isinstance(topology, dict) else {}
        brief = {**brief, "topology": {**topology, "archetype": preset}}
    return compose(brief, profile, None, preset=preset)


def post_config(body: Mapping[str, Any]) -> JsonResponse:
    """The schema with the values a world starts from, and who set each.

    The Advanced sheet used to start from the bare preset, so the fifty-odd
    settings the brief and the planet compile to showed the preset's numbers
    while the build used others. It starts here instead: the land shape, the
    planet type and the brief's choices composed (world/composition.py), with
    the layer that set each field, so an Advanced edit is the only thing
    left to win.
    """
    from world.composition import setting_sources

    try:
        composed = _composed(body)
    except RequestValidationError as error:
        return error.response()
    return JsonResponse({
        "groups": config_schema(composed["config"]),
        "preset": composed["archetype"],
        "planet_profile": composed["planet_profile"],
        "sources": setting_sources(composed),
    })


def _settings_help_payload(preset: str | None, *,
                           values: Mapping[str, Any] | None = None,
                           config: Any = None) -> JsonResponse:
    payload = describe_settings(config if config is not None
                                else _preset_config(preset), values=values)
    payload["preset"] = preset or "balanced"
    payload["previewable"] = previewable()
    return JsonResponse(payload)


def get_settings_help(query: QueryParams) -> JsonResponse:
    """Describe the measured reach of a preset without authored values."""

    return _settings_help_payload(query_value(query, "preset"))


def post_settings_help(body: Mapping[str, Any]) -> JsonResponse:
    """Describe measured reach against the author's current value sheet.

    With a brief or a planet type, the sheet's starting values are the
    composed ones (``post_config``), and the help reads them so.
    """

    try:
        values = optional_object_or_none(
            body, "values", label="Settings values")
        composed = (_composed(body) if body.get("brief") is not None
                    or body.get("planet_profile") else None)
    except RequestValidationError as error:
        return error.response()
    preset_value = body.get("preset") or None
    preset = str(preset_value) if preset_value is not None else None
    return _settings_help_payload(
        preset, values=values,
        config=composed["config"] if composed else None)


def get_setting_preview(query: QueryParams) -> JsonResponse:
    """Compute one setting demonstration using the simulation's real code."""

    field = query_value(query, "field", "") or ""
    preset = query_value(query, "preset")
    raw = query_value(query, "value")
    value: Any = None
    if raw is not None:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = raw
    try:
        return JsonResponse(preview_setting(
            field, value, _preset_config(preset)))
    except KeyError as error:
        return JsonResponse({"error": error_text(error)}, 404)
    except (TypeError, ValueError) as error:
        return JsonResponse({"error": str(error)}, 400)


def get_performance() -> JsonResponse:
    """The memory allowance, and the memory and processors this machine has."""
    from world import performance
    return JsonResponse(performance.describe())


def post_performance(body: Mapping[str, Any]) -> JsonResponse:
    """Set the memory allowance: a whole number of GB, or null for Automatic."""
    from world import performance
    try:
        return JsonResponse(performance.save(dict(body)))
    except (OSError, ValueError, TypeError) as error:
        return JsonResponse({"error": str(error)}, 400)
