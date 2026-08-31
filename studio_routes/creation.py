"""Creation-checklist HTTP adapters.

The world module owns checklist policy and computation.  This adapter owns the
GET/POST request vocabulary, stable validation errors, preset resolution, and
the exact committed grid/history/storage context supplied to that service.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from world.build_history import load as load_build_history
from world.config import CONFIG
from world.creation_checklist import plan as checklist_plan
from world.generation_quality import enforce_studio_quality
from world.manager import worlds_dir
from world.presets import get_preset_config

from studio_routes.parsers import (
    JsonResponse,
    QueryParams,
    RequestValidationError,
    optional_list,
    optional_object,
    query_flag,
    query_value,
)


def studio_grid(config: Any, quick: bool) -> tuple[int, int]:
    """Return the grid a committed Studio run will actually use."""

    resolved, _ = enforce_studio_quality(config, quick=quick)
    return int(resolved.width), int(resolved.height)


def _preset_config(preset: str | None) -> Any:
    return get_preset_config(preset) if preset else CONFIG


def get_creation_checklist(query: QueryParams) -> JsonResponse:
    """Resolve the five-step guide with choices supplied in the query."""

    preset = query_value(query, "preset")
    config = _preset_config(preset)
    quick = query_flag(query, "quick")
    width, height = studio_grid(config, quick)
    payload = checklist_plan(
        path_id=query_value(query, "path", "") or "",
        purpose_id=query_value(query, "purpose", "") or "",
        preset_config=config,
        quick=quick,
        atlas=query_flag(query, "atlas"),
        history=load_build_history(),
        width=width,
        height=height,
        storage_path=worlds_dir(),
    )
    return JsonResponse(payload)


def post_creation_checklist(body: Mapping[str, Any]) -> JsonResponse:
    """Resolve the guide against the author's current Create workspace."""

    try:
        values = optional_object(
            body, "values", label="Settings values")
        visited = optional_list(
            body, "visited", label="Visited steps")
        atlas_options = optional_object(
            body, "atlas_options", label="Atlas options")
    except RequestValidationError as error:
        return error.response()

    preset_value = body.get("preset") or None
    preset = str(preset_value) if preset_value is not None else None
    config = _preset_config(preset)
    quick = bool(body.get("quick"))
    width, height = studio_grid(config, quick)
    payload = checklist_plan(
        path_id=str(body.get("path") or ""),
        purpose_id=str(body.get("purpose") or ""),
        values=values,
        preset_config=config,
        quick=quick,
        atlas=bool(body.get("atlas")),
        atlas_options=atlas_options,
        history=load_build_history(),
        visited=[str(value) for value in visited],
        width=width,
        height=height,
        storage_path=worlds_dir(),
    )
    return JsonResponse(payload)
