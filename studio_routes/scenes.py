"""Scene library and shared authoring routes, rooted outside simulated worlds."""
from collections import OrderedDict
from collections.abc import Mapping
import re
import threading
from typing import Any
import zipfile
from .parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from . import world_actions, world_tools, jobs
from world import scene_projects as scenes
from world import scene_links, scene_hierarchy, scene_tree, scene_hotspots
from world.map_documents import DocumentConflict
from world.document_lock import DocumentBusy
from world.ui_text import Text, error_body

GET = {'map-documents': world_tools.get_map_documents,
       'render-studio/renders': world_tools.get_render_list,
       'render-studio/job': world_tools.get_render_job,
       'render-studio/view': world_tools.get_render_view,
       'render-studio/download': world_tools.get_render_download,
       'render-studio/psd': world_tools.get_render_psd}
POST = {'map-documents': world_actions.post_map_document,
        'render-studio/plan': world_actions.post_render_studio_plan,
        'render-studio/preview': world_actions.post_render_studio_preview,
        'render-studio/preview-layers': world_actions.post_render_studio_preview_layers,
        'render-studio/render': jobs.post_render_studio_render}
SCENE_ROUTES = [('GET', '/api/scenes'), ('POST', '/api/scenes'), ('POST', '/api/scenes/import'), ('POST', '/api/scenes/import-tree'), ('POST', '/api/scenes/import-atlas'), ('POST', '/api/scenes/import-vtt'), ('GET', '/api/scenes/targets'), ('POST', '/api/scenes/site'), ('POST', '/api/scenes/floorplan'), ('POST', '/api/scenes/street')]
SCENE_ROUTES += [(method, '/api/scenes/{scene_id}/' + suffix) for method, suffixes in
    [('GET', [*GET, 'backup', 'tree-backup', 'link', 'hierarchy', 'hotspots', 'settlement-source', 'atlas-source', 'fog', 'views', 'thumbnail', 'tabletop', 'tabletop/player', 'tabletop/context', 'tabletop/ambience', 'tabletop/invite', 'tabletop/npc', 'tabletop/hold-picture', 'ground', 'room-key', 'room-key/export', 'one-page']), ('POST', [*POST, 'trash', 'restore', 'link', 'hierarchy', 'hotspots', 'interior', 'underground', 'fog', 'views', 'tabletop', 'tabletop/render', 'tabletop/invite', 'tabletop/npc', 'room-key'])] for suffix in suffixes]

#: Thumbnails drawn this session, by (scene, map, saved version). A version
#: never changes once saved, so a picture of it never goes stale.
THUMBNAIL_WIDTH = 320
_THUMBNAILS: OrderedDict[tuple[str, str, int], bytes] = OrderedDict()
_THUMBNAILS_KEPT = 64
_THUMBNAIL_LOCK = threading.Lock()


def scene_thumbnail(identifier: str, document: str) -> RouteResponse:
    """A small picture of a scene's saved map, for its card in the library.

    Drawn by the same renderer as the scene's own preview, at card size, so
    two scenes with the same name ("My scene") are told apart by what they
    show rather than by opening each.
    """
    import os
    import tempfile
    from world import render_studio
    from world.map_documents import read_document
    folder = scenes.resolve(identifier)
    saved = read_document(folder, document)
    key = (identifier, saved['id'], saved['revision'])
    with _THUMBNAIL_LOCK:
        image = _THUMBNAILS.get(key)
        if image is not None:
            _THUMBNAILS.move_to_end(key)
    if image is None:
        with tempfile.TemporaryDirectory(prefix='atlas-scene-thumbnail-') as scratch:
            target = os.path.join(scratch, 'thumbnail.png')
            render_studio.preview(str(folder), target, width=THUMBNAIL_WIDTH,
                                  **world_actions.render_studio_options(saved['settings']))
            with open(target, 'rb') as handle:
                image = handle.read()
        with _THUMBNAIL_LOCK:
            _THUMBNAILS[key] = image
            while len(_THUMBNAILS) > _THUMBNAILS_KEPT:
                _THUMBNAILS.popitem(last=False)
    # The address names the saved version, so the browser may keep it.
    return BinaryResponse(image, content_type='image/png', cache_control='private, max-age=86400')


def tabletop_picture(identifier: str, document: str, floor: int | None,
                     context: Mapping[str, Any] | None = None) -> RouteResponse:
    """The table's map as drawn for its doors and floor, before any fog."""
    from copy import deepcopy
    from world import tabletop
    from world.map_documents import read_document
    folder = scenes.resolve(identifier)
    saved = read_document(folder, document)
    view = tabletop.read(identifier, saved['id'], floor=floor)
    settings = deepcopy(saved['settings'])
    settings['appearance'] = tabletop.effective_appearance(settings['appearance'], view['state'])
    settings['appearance']['scene']['level'] = view['floor']
    return world_actions.post_render_studio_preview(identifier, str(folder), settings, context or {})


def dispatch_scene_route(
        method: str, path: str, *, body: Mapping[str, Any] | None = None,
        query: QueryParams | None = None,
        context: Mapping[str, Any] | None = None) -> RouteResponse | None:
    if path != '/api/scenes' and not path.startswith('/api/scenes/'):
        return None
    body, query, context = body or {}, query or {}, context or {}
    try:
        if path == '/api/scenes':
            if method == 'GET':
                listed = scenes.listing(**{
                    key: (query.get(key) or [None])[0] for key in ('world_id', 'region_id', 'feature_id', 'article_id')})
                # Each card says when its map was saved and draws that version.
                for row in listed['scenes']:
                    row.update(scenes.saved_state(scenes.root() / row['id']))
                return JsonResponse(listed)
            if method == 'POST': return JsonResponse({'scene': scenes.create(body.get('name'), body.get('canvas', 'square'), body.get('parent_id', ''), settlement_source=body.get('settlement_source'), image=body.get('image'), request_id=body.get('request_id'), link=body.get('link'), grid=body.get('grid'), city=body.get('city'))}, 201)
        if path == '/api/scenes/battle-map' and method == 'POST':
            # The tabletop's "Make a battle map here": the ground where a
            # campaign's party stands, as a new scene (world/battle_ground.py).
            from world import battle_ground
            return JsonResponse(battle_ground.make_for_campaign(body.get('world_id'), body.get('campaign_id')), 201)
        if path == '/api/scenes/import-tree' and method == 'POST':
            return JsonResponse(scene_tree.import_backup(body.get('archive')), 201)
        if path == '/api/scenes/import' and method == 'POST':
            return JsonResponse({'scene': scenes.import_backup(body.get('archive'))}, 201)
        if path == '/api/scenes/import-atlas' and method == 'POST':
            from world import atlas_vtt_import
            if not body.get('scene_path'):
                return JsonResponse(atlas_vtt_import.inspect(body.get('archive')))
            return JsonResponse({'scene': atlas_vtt_import.import_scene(body.get('archive'), body.get('scene_path'), link=body.get('link'))}, 201)
        if path == '/api/scenes/import-vtt' and method == 'POST':
            # A Universal VTT battle map (.dd2vtt/.uvtt) from Dungeondraft,
            # Dungeon Alchemist and others: walls, doors, lights and picture.
            from world import uvtt_import
            scene, report = uvtt_import.import_scene(body.get('data'), body.get('name') or '',
                                                     link=body.get('link'), parent_id=body.get('parent_id') or '')
            return JsonResponse({'scene': scene, 'report': report}, 201)
        if path == '/api/scenes/street' and method == 'POST':
            from world.scene_street import create
            return JsonResponse({'scene': create(body)}, 201)
        if path == '/api/scenes/floorplan' and method == 'POST':
            from world.floorplan.workshop import propose
            return JsonResponse(propose(body))
        if path == '/api/scenes/site' and method == 'POST':
            # A ship, an airship or a built dungeon as linked levels
            # (world/site_builder.py): reviewed first, then made.
            from world import site_builder
            try:
                if body.get('action') == 'preview':
                    return JsonResponse(site_builder.preview(body))
                if body.get('action') == 'create':
                    return JsonResponse(site_builder.create(body), 201)
            except site_builder.Changed as error:
                return JsonResponse(error_body(error), 409)
            return JsonResponse(error_body(Text("Choose preview or create")), 400)
        if path == '/api/scenes/targets' and method == 'GET':
            return JsonResponse(scene_links.targets((query.get('world_id') or [None])[0]))
        match = re.fullmatch(r'/api/scenes/(scene_[0-9a-f]{32})/(.+)', path)
        if not match: return JsonResponse(error_body(Text("Unknown scene endpoint")), 404)
        identifier, suffix = match.groups()
        if suffix.startswith('tabletop'):
            from world import tabletop
            document = (query.get('document') or ['composition'])[0]
            floor = int(query['floor'][0]) if 'floor' in query else None
            if suffix == 'tabletop/npc' and method == 'GET':
                # Someone the party meets, named in the place's own tongue.
                from world import quick_npc
                return JsonResponse(quick_npc.make(identifier, gender=(query.get('gender') or [''])[0]))
            if suffix == 'tabletop/npc' and method == 'POST':
                # Keep the quick NPC as a character page in the linked world.
                from world import quick_npc
                return JsonResponse(quick_npc.keep(identifier, body))
            if suffix == 'tabletop/context' and method == 'GET':
                return JsonResponse(tabletop.context(identifier))
            if suffix == 'tabletop/ambience' and method == 'GET':
                # What the table's ambience is chosen from: place, map and weather.
                from world import tabletop_ambience
                return JsonResponse(tabletop_ambience.read(identifier, document, floor))
            if suffix in ('tabletop', 'tabletop/player') and method == 'GET':
                return JsonResponse(tabletop.read(identifier, document, player=suffix.endswith('/player'), floor=floor))
            if suffix == 'tabletop' and method == 'POST':
                return JsonResponse(tabletop.save(identifier, body))
            if suffix == 'tabletop/hold-picture' and method == 'GET':
                # The picture on the players' held screen (tabletop.show_display).
                held = tabletop.hold_picture(identifier, document, floor)
                if held is None:
                    return JsonResponse(error_body(Text("The players' screen shows no picture")), 404)
                return BinaryResponse(held[0], content_type=held[1], cache_control='no-store')
            if suffix == 'tabletop/render' and method == 'POST':
                return tabletop_picture(identifier, body.get('document', 'composition'), body.get('floor'), context)
            if suffix == 'tabletop/invite':
                # Players on the local network (studio_routes/tabletop_lan.py).
                from . import tabletop_lan
                if method == 'GET': return JsonResponse(tabletop_lan.status(identifier))
                if method == 'POST': return JsonResponse(tabletop_lan.command(identifier, body))
        if suffix == 'ground' and method == 'GET':
            # The linked place's ground, laid out as a starting battle map.
            from world import battle_ground
            # ?inside=1: the rock under the place, read as a cave.
            if (query.get('inside') or [''])[0] == '1':
                return JsonResponse(battle_ground.read_cave(identifier))
            return JsonResponse(battle_ground.read(identifier, (query.get('season') or [None])[0] or None))
        if suffix == 'thumbnail' and method == 'GET':
            return scene_thumbnail(identifier, (query.get('document') or ['composition'])[0])
        if suffix == 'atlas-source' and method == 'GET':
            from world.atlas_vtt_import import read
            return JsonResponse({'source': read(scenes.resolve(identifier))})
        if suffix == 'settlement-source' and method == 'GET':
            from world.settlement_source import read
            folder = scenes.resolve(identifier)
            return JsonResponse({'source': read(folder), 'scene': scenes.metadata(folder)})
        if suffix == 'interior' and method == 'POST':
            # Step inside a building of a settlement scene: a child scene of
            # its footprint, walls and door, and a hotspot on the building.
            from world import scene_interiors
            return JsonResponse(scene_interiors.create(identifier, body.get('x'), body.get('y'),
                                                       body.get('document') or 'composition',
                                                       body.get('storeys', 'auto'), floor_asset=body.get('floor_asset'),
                                                       building_id=body.get('building_id'),
                                                       residents=body.get('residents')), 201)
        if suffix == 'underground' and method == 'POST':
            # A city's underground under its street scene: a child scene of its
            # sewers, cisterns, catacombs and tunnels, with the ways down and up.
            from world import scene_underground
            return JsonResponse(scene_underground.create(identifier, body), 201)
        if suffix == 'fog':
            # Fog of war: what the players have been shown, per map and floor.
            from world import scene_fog
            if method == 'GET': return JsonResponse(scene_fog.read(identifier, (query.get('document') or ['composition'])[0]))
            if method == 'POST': return JsonResponse(scene_fog.save(identifier, body))
        if suffix == 'one-page' and method == 'GET':
            # The whole site, or this scene, on one page (world/one_page_dungeon.py).
            from world import one_page_dungeon
            paper = (query.get('paper') or ['a4'])[0]
            players = (query.get('players') or ['0'])[0] == '1'
            return BinaryResponse(one_page_dungeon.pdf(identifier, paper, players), content_type='application/pdf')
        if suffix.startswith('room-key'):
            # A dungeon's numbered rooms and the game master's key (world/room_key.py).
            from world import room_key
            if suffix == 'room-key/export' and method == 'GET':
                players = (query.get('players') or ['0'])[0] == '1'
                chosen = (query.get('format') or ['md'])[0]
                if chosen == 'pdf':
                    return BinaryResponse(room_key.pdf(identifier, players), content_type='application/pdf')
                if chosen == 'sheet':
                    # The scene sheet: the battle map with its grid, then the key.
                    return BinaryResponse(room_key.sheet(identifier, players), content_type='application/pdf')
                return BinaryResponse(room_key.markdown(identifier, players).encode(),
                                      content_type='text/markdown; charset=utf-8')
            if suffix == 'room-key' and method == 'GET': return JsonResponse(room_key.read(identifier))
            if suffix == 'room-key' and method == 'POST': return JsonResponse(room_key.save(identifier, body))
        if suffix == 'views':
            # The isometric picture's settings and the saved viewpoints.
            from world import scene_views
            if method == 'GET': return JsonResponse(scene_views.read(identifier))
            if method == 'POST': return JsonResponse(scene_views.save(identifier, body))
        if suffix == 'hotspots':
            if method == 'GET': return JsonResponse(scene_hotspots.read(identifier))
            if method == 'POST': return JsonResponse(scene_hotspots.save(identifier, body))
        if suffix == 'hierarchy':
            if method == 'GET': return JsonResponse(scene_hierarchy.read(identifier))
            if method == 'POST' and 'inherit' in body:
                # What a child scene takes from its parent (scene_inherit).
                from world import scene_inherit
                return JsonResponse(scene_inherit.save(identifier, body))
            if method == 'POST': return JsonResponse(scene_hierarchy.save(identifier, body))
        if suffix == 'link':
            if 'rebuild_world_id' in query or 'rebuild_world_id' in body:
                from world import rebuild_scene_links
                if method == 'GET': return JsonResponse(rebuild_scene_links.preview(identifier, query['rebuild_world_id'][0]))
                if method == 'POST': return JsonResponse(rebuild_scene_links.save(identifier, body))
            if method == 'GET': return JsonResponse(scene_links.read(identifier))
            if method == 'POST': return JsonResponse(scene_links.save(identifier, body))
        if method == 'POST' and suffix in ('trash', 'restore'):
            job = context.get('render_job', lambda _: {})(identifier) or {}
            if job.get('status') in ('running', 'queued'):
                return JsonResponse(error_body(Text("Wait for this scene render to finish before moving the "
                                                    "project")), 409)
            scenes.move(identifier, restore=suffix == 'restore')
            return JsonResponse({'ok': True})
        folder = str(scenes.resolve(identifier))
        scenes.metadata(scenes.resolve(identifier))
        if method == 'GET' and suffix == 'tree-backup':
            return BinaryResponse(scene_tree.export_backup(identifier), content_type='application/zip')
        if method == 'GET' and suffix == 'backup':
            return BinaryResponse(scenes.export_backup(identifier), content_type='application/zip')
        if method == 'GET' and suffix in GET:
            return GET[suffix](identifier, folder, query, {}, context)
        if method == 'POST' and suffix in POST:
            # An artwork original carries no settings; the map saved with it is checked then.
            if not (suffix == 'map-documents' and body.get('action') in ('original', 'read-originals', 'keep-originals')):
                scenes.require_local(body.get('settings') if suffix == 'map-documents' else body)
            response = POST[suffix](identifier, folder, body, context)
            if suffix == 'map-documents' and response.status == 200 and 'settings' in body:
                # A saved map may set this scene's own sun or dark, and the
                # children that follow it follow the change (scene_inherit).
                from world import scene_inherit
                try:
                    if scene_inherit.settle(scenes.resolve(identifier), body.get('id')):
                        # A new map was brought up to the parent: hand back
                        # the version that now stands, not the one sent.
                        from world.map_documents import read_document
                        document = read_document(scenes.resolve(identifier), body.get('id'))
                        response = JsonResponse({**response.body, 'document': document}, response.status)
                except (OSError, ValueError, KeyError, TypeError, DocumentBusy) as error:
                    # The map is saved; only passing it on went wrong, and says so.
                    response = JsonResponse({**response.body, 'following_error': str(error)}, response.status)
            return response
        return JsonResponse(error_body(Text("Unknown scene endpoint")), 404)
    except (DocumentConflict, DocumentBusy) as error:
        return JsonResponse(error_body(error), 409)
    except FileNotFoundError as error:
        return JsonResponse(error_body(error), 404)
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile) as error:
        return JsonResponse(error_body(error), 400)
