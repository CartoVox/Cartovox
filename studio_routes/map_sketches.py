"""Read and save an individual personal map sketch layer."""
from studio_routes.parsers import JsonResponse, query_value
from world import map_sketches
from world.map_documents import DocumentConflict
from world.ui_text import error_body


def get_map_sketches(_world_id, world_dir, query, _params):
    try:
        return JsonResponse(map_sketches.read(world_dir, query_value(query, "layer", "")))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_map_sketches(_world_id, world_dir, body, _context):
    try:
        return JsonResponse(map_sketches.save(
            world_dir, body.get("layer"), body.get("revision"), body.get("marks")))
    except DocumentConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
