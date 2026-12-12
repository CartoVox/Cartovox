"""Common response for a cost-only request or one refused before launch."""

from __future__ import annotations

from typing import Any, Mapping

from studio_routes.parsers import JsonResponse


def precheck(body: Mapping[str, Any], forecast: Mapping[str, Any]) -> JsonResponse | None:
    if forecast["fits"] is False:
        return JsonResponse({"error": forecast["error"], "refused": True,
                             "i18n": {"error": forecast["i18n"]["error"]},
                             "cost": forecast}, 409)
    if (body or {}).get("estimate_only") is True:
        return JsonResponse({"cost": forecast})
    return None
