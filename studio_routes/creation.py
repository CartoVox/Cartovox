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
from world.ui_text import Text, sidecars

from studio_routes.parsers import (
    JsonResponse,
    QueryParams,
    RequestValidationError,
    optional_list,
    optional_object,
    query_flag,
    query_value,
)


def studio_grid(config: Any, tier: str) -> tuple[int, int]:
    """Return the grid a committed Studio run will actually use."""

    resolved, _ = enforce_studio_quality(config, tier=tier)
    return int(resolved.width), int(resolved.height)


def _preset_config(preset: str | None) -> Any:
    return get_preset_config(preset) if preset else CONFIG


def get_creation_checklist(query: QueryParams) -> JsonResponse:
    """Resolve the five-step guide with choices supplied in the query."""

    preset = query_value(query, "preset")
    config = _preset_config(preset)
    tier = query_value(query, "tier", "full") or "full"
    width, height = studio_grid(config, tier)
    payload = checklist_plan(
        path_id=query_value(query, "path", "") or "",
        purpose_id=query_value(query, "purpose", "") or "",
        preset_config=config,
        tier=tier,
        atlas=query_flag(query, "atlas"),
        history=load_build_history(),
        width=width,
        height=height,
        storage_path=worlds_dir(),
    )
    # The sentences are Text; the client says them in the reader's language.
    return JsonResponse(sidecars(payload))


def post_creation_checklist(body: Mapping[str, Any]) -> JsonResponse:
    """Resolve the guide against the author's current Create workspace."""

    fit_budget_bytes = None
    fit = False
    try:
        values = optional_object(
            body, "values", label="Settings values")
        visited = optional_list(
            body, "visited", label="Visited steps")
        atlas_options = optional_object(
            body, "atlas_options", label="Atlas options")
        generation_inputs = optional_object(body, 'generation_inputs', label='Generation inputs') if 'generation_inputs' in body else None
        fit = body.get('fit') is True
        requested_budget = body.get('fit_budget_bytes')
        if requested_budget is not None:
            if isinstance(requested_budget, bool) or not isinstance(requested_budget, (int, float)) \
                    or not 0 <= int(requested_budget):
                raise RequestValidationError('Memory budget must be a whole number of bytes.')
            fit_budget_bytes = int(requested_budget)
        if generation_inputs is not None:
            # Match Build's nullable brief/profile/intent vocabulary while
            # rejecting an override container composition cannot read.
            optional_object(generation_inputs, 'overrides', label='Generation overrides')
            from world.generation_inputs import structural_inputs
            generation_inputs = structural_inputs(generation_inputs)
    except RequestValidationError as error:
        return error.response()

    preset_value = body.get("preset") or None
    preset = str(preset_value) if preset_value is not None else None
    config = _preset_config(preset)
    tier = str(body.get("tier") or "full")
    from world.low_memory import normalize, validate_run
    try:
        memory_profile = normalize(body.get('memory_profile'))
        validate_run(memory_profile, tier=tier, atlas=bool(body.get('atlas')))
    except ValueError as error:
        return JsonResponse({'error': str(error)}, 400)
    if (fit or fit_budget_bytes is not None) and memory_profile == 'low_memory':
        return JsonResponse(sidecars({'error': Text(
            'Fit to my memory uses the Standard build performance profile.')}), 400)
    if (fit or fit_budget_bytes is not None) and fit_budget_bytes is None:
        from world.generation_preflight import fit_budget_default_bytes
        fit_budget_bytes = fit_budget_default_bytes()
    width, height = studio_grid(config, tier)
    payload = checklist_plan(
        path_id=str(body.get("path") or ""),
        purpose_id=str(body.get("purpose") or ""),
        values=values,
        preset_config=config,
        tier=tier,
        atlas=bool(body.get("atlas")),
        atlas_options=atlas_options,
        history=load_build_history(),
        visited=[str(value) for value in visited],
        width=width,
        height=height,
        storage_path=worlds_dir(),
        memory_profile=memory_profile,
        **({'fit_budget_bytes': fit_budget_bytes} if fit_budget_bytes is not None else {}),
        **({'generation_inputs': {**generation_inputs, 'preset': preset},
            'source_kind': 'imported' if body.get('terrain_import') else 'authored' if body.get('nation_brief') else 'procedural'}
           if generation_inputs is not None else {}),
    )
    # The sentences are Text; the client says them in the reader's language.
    return JsonResponse(sidecars(payload))


def get_example_world(snapshot: Mapping[str, Any]) -> JsonResponse:
    """Report whether the example world exists, is building, or is available.

    The generation snapshot is the only place that knows a build is in flight,
    and a half-built project is on disk with an incomplete manifest, so the
    two have to be read together to tell "building" from "broken".
    """
    from world.example_world import example_state

    running = (snapshot or {}).get("running") or []
    # Only a build is the example being made: the shipped example draws its
    # plates in a job of its own once it is already open.
    busy = [str(row.get("world_id") or "") for row in running
            if str(row.get("kind") or "generation") == "generation"]
    return JsonResponse(example_state(worlds_dir(), busy_world_ids=busy))
