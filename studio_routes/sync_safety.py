"""Read and resolve project session/conflict editions through the existing world."""
from typing import Any
from collections.abc import Mapping
from studio_routes.world_read_common import Query
from studio_routes.parsers import JsonResponse
from world.ui_text import Text, error_body


def get_sync_safety(_world_id: str, world_dir: str, _query: Query, _params: Mapping[str, str]) -> JsonResponse:
    from world import edit_session, sync_conflicts
    try:return JsonResponse(dict(**sync_conflicts.scan(world_dir), session=edit_session.state(world_dir)))
    except (OSError,ValueError) as error:return JsonResponse({'error':str(error)},400)


def post_sync_safety(world_id: str, world_dir: str, body: Mapping[str, Any], _context: Mapping[str, Any]) -> JsonResponse:
    from world import edit_session, sync_conflicts
    from world.document_lock import DocumentBusy, document_lock
    from world.jobs import REGISTRY
    try:
        action=body.get('action')
        if action=='preview':return JsonResponse(sync_conflicts.preview(world_dir,body.get('id')))
        with document_lock(world_dir), REGISTRY.lock:
            if (REGISTRY.jobs.get(world_id) or {}).get('status') in ('queued','running','starting'):
                return JsonResponse(error_body(Text("Wait for this world’s build before resolving copies or "
                                                    "releasing its edit session.")),409)
            status=edit_session.state(world_dir)
            if action=='release-session':return JsonResponse(edit_session.release(world_dir,body.get('token')))
            if action=='resolve':
                if status['owner'] and not status['owned']:
                    raise sync_conflicts.SyncConflict('Release a stale session first; a live foreign writer cannot be resolved here.')
                return JsonResponse(sync_conflicts.resolve(world_dir,body.get('id'),body.get('token'),body.get('choice')))
            raise ValueError('Unknown sync safety action')
    except (sync_conflicts.SyncConflict,DocumentBusy) as error:return JsonResponse({'error':str(error),'reason':'project_sync_conflict'},409)
    except (OSError,ValueError,TypeError) as error:return JsonResponse({'error':str(error)},400)
