"""Common response for a cost-only request or one refused before launch."""

from studio_routes.parsers import JsonResponse


def precheck(body, forecast):
    if forecast["fits"] is False:
        return JsonResponse({"error": forecast["error"], "refused": True,
                             "i18n": {"error": forecast["i18n"]["error"]},
                             "cost": forecast}, 409)
    if (body or {}).get("estimate_only") is True:
        return JsonResponse({"cost": forecast})
    return None
