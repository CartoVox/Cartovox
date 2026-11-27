"""The world's own colour ramps (world/colour_ramps.py): read, and saved
whole by the Colour ramp studio."""
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import JsonResponse
from world import colour_ramps
from world.ui_text import error_body


def get_colour_ramps(_world_id: str, world_dir: str, _query: Mapping,
                     _params: Mapping) -> JsonResponse:
    return JsonResponse(colour_ramps.read(world_dir))


def patch_colour_ramps(_world_id: str, world_dir: str, body: Mapping[str, Any],
                       _params: Mapping) -> JsonResponse:
    """Save the whole list (``ramps``), or add a shared preset's ramps to
    it (``preset``)."""
    try:
        if "preset" in body:
            kept = colour_ramps.load(world_dir)
            ramps = kept + colour_ramps.from_preset(body.get("preset"))
        else:
            ramps = body.get("ramps")
        return JsonResponse(colour_ramps.save(world_dir, ramps))
    except (OSError, ValueError, TypeError) as error:
        return JsonResponse(error_body(error), 400)
