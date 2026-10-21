"""Library collection routes; mutation guards are supplied by the job registry."""
from collections.abc import Callable, Collection, Mapping
import json
import re
from typing import Any, TypedDict
import zipfile
from world import world_collection as collection
from world.document_lock import DocumentBusy
from .parsers import BinaryResponse, FileResponse, JsonObject, JsonResponse, RouteResponse


class _CollectionContext(TypedDict, total=False):
    active_worlds: Collection[str]
    with_idle: Callable[[str, Callable[[], JsonObject]], JsonObject]

COLLECTION_ROUTES = [('GET','/api/collection')]
COLLECTION_ROUTES += [('GET','/api/collection/{card_id}/'+name) for name in ('image','thumbnail','record','backup')]
COLLECTION_ROUTES += [('POST','/api/collection/{card_id}/'+name) for name in ('archive','restore','favorite','discard')]


def dispatch_collection_route(method: str, path: str, *,
                              body: Mapping[str, Any] | None = None,
                              context: _CollectionContext | None = None
                              ) -> RouteResponse | None:
    if path=='/api/collection' and method=='GET':
        try: return JsonResponse(collection.listing(active_worlds=(context or {}).get('active_worlds',())))
        except (OSError,ValueError,DocumentBusy) as exc: return JsonResponse({'error':str(exc)},409)
    match=re.fullmatch(r'/api/collection/(card_[0-9a-f]{32})/(image|thumbnail|record|backup|archive|restore|favorite|discard)',path)
    if not match:return None
    identifier,action=match.groups(); body=body or {};context=context or {}
    try:
        if method=='GET':
            if action=='image':return BinaryResponse(collection.card_image(identifier),'image/png')
            if action=='thumbnail':return FileResponse(str(collection.safe_folder(collection.card_folder(identifier)/'thumbnail.png')),content_type='image/png')
            if action=='record':return BinaryResponse((json.dumps(collection.read(identifier),indent=2,ensure_ascii=False)+'\n').encode(),'application/json')
            if action=='backup':return FileResponse(str(collection.archive_file(collection.read(identifier))),download_name=identifier+'.cartovox',content_type='application/zip')
        if method=='POST' and action in ('archive','restore','favorite','discard'):
            def run() -> JsonObject:
                if action=='favorite':return collection.favorite(identifier,body.get('is_favorite'))
                if action=='archive':return collection.archive(identifier,prepare_only=body.get('preview') is True)
                if action=='discard':return collection.discard_preview(identifier)
                return getattr(collection,action)(identifier)
            card=collection.read(identifier)
            guarded=context.get('with_idle')
            result=guarded(card['world_id'],run) if guarded and action in ('archive','restore') else run()
            return JsonResponse({'card':result})
    except FileNotFoundError as exc:return JsonResponse({'error':str(exc)},404)
    except (OSError,ValueError,TypeError,KeyError,DocumentBusy,zipfile.BadZipFile) as exc:
        return JsonResponse({'error':str(exc)},409 if isinstance(exc,DocumentBusy) else 400)
    return None
