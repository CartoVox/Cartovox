"""Story canvases (world/story_canvas.py): read, save and export the boards.

``GET /api/worlds/<id>/story-canvases`` lists the world's boards and the
map pictures a crop can be cut from; with ``board=<id>`` it answers that
board with what its cards now say (names, kinds, facts, missing things),
and with ``search=1`` the gazetteer's matches for a card to pin.
``POST`` creates, saves (naming the revision it read; 409 with the board as
it stands when another window saved first), deletes a board or keeps a
picture. ``GET /api/worlds/<id>/export/story-canvas`` sends one board as
PNG, SVG, PDF, JSON or an Obsidian canvas, player-safe with ``player=1``.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.world_read_common import Query
from world import story_canvas
from world.ui_text import error_body, sidecars


def _missing(exc: KeyError) -> dict[str, Any]:
    from world.ui_text import Text
    said = exc.args[0] if exc.args and isinstance(exc.args[0], Text) else Text("Story canvas not found")
    return error_body(said)


def _answer(world_dir: str, board: Mapping[str, Any], player: bool = False) -> dict[str, Any]:
    shown = story_canvas.player_view(board) if player else board
    return sidecars({"board": shown, **story_canvas.resolve(world_dir, shown),
                     "maps": story_canvas.map_sources(world_dir)})


def get_story_canvases(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    try:
        sheet = query_value(query, "sheet", "")
        if sheet:
            import io
            from world.closer_sheets import relief
            buf = io.BytesIO()
            relief(world_dir, sheet).save(buf, format="PNG")
            return BinaryResponse(buf.getvalue(), "image/png", cache_control="no-cache")
        if query_flag(query, "search"):
            limit = query_value(query, "limit", "30") or "30"
            return JsonResponse(sidecars(story_canvas.search_entities(
                world_dir, query_value(query, "q", "") or "", query_value(query, "group", "") or "",
                query_value(query, "kind", "") or "", int(limit) if str(limit).isdigit() else 30)))
        board_id = query_value(query, "board", "")
        if board_id:
            return JsonResponse(_answer(world_dir, story_canvas.board(world_dir, board_id),
                                        query_flag(query, "player")))
        story_canvas.prune_unused_images(world_dir, grace_seconds=300.0)
        return JsonResponse({"boards": [story_canvas.summary(row) for row in story_canvas.boards(world_dir)],
                             "trash": [] if query_flag(query, "player") else story_canvas.trash(world_dir),
                             "maps": sidecars(story_canvas.map_sources(world_dir))})
    except KeyError as exc:
        return JsonResponse(_missing(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_story_canvases(_world_id: str, world_dir: str, body: Mapping[str, Any],
                        _context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    action = str(body.get("action") or "save")
    try:
        if action == "create":
            made = story_canvas.create(world_dir, body.get("title"), body.get("from_board"))
            return JsonResponse({**_answer(world_dir, made),
                                 "boards": [story_canvas.summary(row) for row in story_canvas.boards(world_dir)]})
        if action == "import":
            made = story_canvas.import_board(world_dir, body.get("data"))
            return JsonResponse({**_answer(world_dir, made),
                                 "boards": [story_canvas.summary(row) for row in story_canvas.boards(world_dir)]})
        if action == "save":
            saved = story_canvas.save(world_dir, body.get("board_id"), body.get("revision"), body.get("board"))
            return JsonResponse(_answer(world_dir, saved))
        if action == "delete":
            rows = story_canvas.delete(world_dir, body.get("board_id"), body.get("revision"))
            return JsonResponse({"boards": [story_canvas.summary(row) for row in rows],
                                 "trash": story_canvas.trash(world_dir)})
        if action == "restore":
            restored = story_canvas.restore(world_dir, body.get("board_id"))
            return JsonResponse({**_answer(world_dir, restored), "trash": story_canvas.trash(world_dir),
                                 "boards": [story_canvas.summary(row) for row in story_canvas.boards(world_dir)]})
        if action == "image":
            return JsonResponse(story_canvas.add_image(world_dir, body.get("data")))
        from world.ui_text import Text
        return JsonResponse(error_body(Text("Unknown story canvas action")), 400)
    except story_canvas.CanvasConflict as exc:
        return JsonResponse({**error_body(exc), **_answer(world_dir, exc.board)}, 409)
    except KeyError as exc:
        return JsonResponse(_missing(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_story_canvas_export(_world_id: str, world_dir: str, query: Query,
                            _params: Mapping[str, str]) -> RouteResponse:
    from world import story_canvas_render
    from world.ui_text import language
    try:
        body, content_type = story_canvas_render.export(
            world_dir, query_value(query, "board", ""), query_value(query, "format", "png") or "png",
            player=query_flag(query, "player"), lang=language(query_value(query, "lang", "en")))
        return BinaryResponse(body, content_type, cache_control="no-store")
    except KeyError as exc:
        return JsonResponse(_missing(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
