"""The native window's liveness response, available before route imports."""

from studio_routes.parsers import JsonResponse


HEALTH_PATH = "/api/health"


def get_health() -> JsonResponse:
    return JsonResponse({"status": "ok", "app": "CartoVox"})
