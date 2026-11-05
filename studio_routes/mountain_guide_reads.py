"""``GET /api/worlds/{id}/mountain-guide``: how the last build answered the
author's mountain guide (world/mountain_guide.py ``review``)."""

from collections.abc import Mapping

from studio_routes.parsers import JsonResponse
from studio_routes.world_read_common import Query


def get_mountain_guide(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.mountain_guide import world_review
    try:
        return JsonResponse(world_review(world_dir))
    except (OSError, ValueError) as error:
        return JsonResponse({"error": f"The mountain guide could not be read: {error}"}, 400)
