"""Read-only previews for authored realm governments during Create."""

from collections.abc import Mapping
from typing import Any

from .parsers import JsonResponse
from world.ui_text import error_body, sidecars


def get_government_catalog() -> JsonResponse:
    from world.government import catalog

    return JsonResponse({"government": catalog()})


def post_government_preview(body: Mapping[str, Any]) -> JsonResponse:
    from world.government import design

    government = body.get("government")
    if not isinstance(government, dict):
        return JsonResponse({"error": "government must be an object"}, 400)
    try:
        # The composed name with its message beside it (world/ui_text.py).
        return JsonResponse(sidecars({"government": design(government)}))
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
