"""Cave previews and atomic scene publication from saved rock readings."""
from collections.abc import Mapping
from typing import Any
from studio_routes.parsers import JsonResponse
from world.ui_text import Text, error_body


def post_cave_scene(world_id: str, world_dir: str, body: Mapping[str, Any],
                    _context: Mapping[str, Any]) -> JsonResponse:
    from world import cave_scenes
    from world.document_lock import DocumentBusy
    from world.jobs import REGISTRY
    with REGISTRY.lock:
        if (REGISTRY.jobs.get(world_id) or {}).get('status') in ('running','queued','starting'):
            return JsonResponse(error_body(Text("Wait for this world’s build before previewing or saving a "
                                                "cave.")),409)
        try:
            action=body.get('action')
            if action=='preview':return JsonResponse(cave_scenes.preview(world_dir,body))
            if action=='create':return JsonResponse(cave_scenes.publish(world_dir,body),201)
            raise ValueError('Unknown cave scene action')
        except cave_scenes.Changed as error:return JsonResponse({'error':str(error)},409)
        except DocumentBusy as error:return JsonResponse({'error':str(error)},409)
        except (ValueError,KeyError,TypeError,OSError,EOFError) as error:
            return JsonResponse({'error':str(error)},400)
