"""``GET /api/worlds/{id}/plate-motions``: each plate as the editor's Plate
motion tool shows it (world/plate_motion.py)."""

from collections.abc import Mapping

from studio_routes.parsers import JsonResponse
from studio_routes.world_read_common import Query
from world.ui_text import error_body


def get_plate_motions(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.plate_motion import world_plates
    try:
        return JsonResponse(world_plates(world_dir))
    except LookupError as error:
        return JsonResponse(error_body(error), 409)
    except (OSError, KeyError, ValueError) as error:
        return JsonResponse({"error": f"The plates could not be read: {error}"}, 400)
