"""Declarative adapters for synchronous saved-world mutations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import math
import os
import re
from typing import Any, Literal

from studio_routes.parsers import JsonResponse, error_text
from studio_routes.underworld import put_underworld_edits
from studio_routes.world_read_common import unreadable_project_file
from studio_routes.map_measurements import patch_map_measurements
from studio_routes.colour_ramps import patch_colour_ramps
from studio_routes.style_packs import patch_style_pack
from studio_routes.furniture_designs import patch_furniture_designs
from studio_routes.observatory import (
    patch_body_maps, patch_constellation_lore, patch_constellations, patch_neighbourhood, patch_observatory)
from studio_routes.society import patch_dynasty, patch_family_chart, patch_family_gedcom, patch_given_names
from studio_routes.calendars import patch_calendars
from studio_routes.wildlife import patch_food_web, patch_wildlife
from world.manifest import UnreadableProjectFile
from studio_routes.request import resolve_world_directory
from world.manifest import load_manifest, read_json, record_revision
from world.ui_text import Text, error_body


Body = Mapping[str, Any]
RouteAdapter = Callable[[str, str, Body, Mapping[str, str]], JsonResponse]


@dataclass(frozen=True)
class WorldMutationRoute:
    """One synchronous mutation rooted at a validated saved world."""

    method: Literal["PATCH", "PUT"]
    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str | None,
                 adapter: RouteAdapter, *, method: Literal["PATCH", "PUT"] = "PATCH") -> WorldMutationRoute:
    tail = "" if suffix is None else f"/{suffix}"
    return WorldMutationRoute(
        method=method,
        pattern=pattern,
        expression=re.compile(
            rf"^/api/worlds/(?P<world_id>[^/]+){tail}$"),
        adapter=adapter,
    )


def patch_campaign_invite(world_id: str, world_dir: str, body: Body,
                           _params: Mapping[str, str]) -> JsonResponse:
    from .tabletop_lan import campaign_command
    try:
        return JsonResponse(campaign_command(world_id, world_dir, body))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def patch_historical_map(_world_id: str, world_dir: str, body: Body,
                         _params: Mapping[str, str]) -> JsonResponse:
    from world.historical_maps import ChronicleConflict, update_historical_map
    try:
        return JsonResponse(update_historical_map(world_dir, body))
    except ChronicleConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_regional_projects(_world_id: str, world_dir: str, body: Body,
                            _params: Mapping[str, str]) -> JsonResponse:
    try:
        from studio_routes.job_costs import precheck
        from world.regional_projects import update_regional_projects
        result = update_regional_projects(world_dir, body)
        if "cost" in result:
            return precheck(body, result["cost"])
        return JsonResponse(result)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_tags(_world_id: str, world_dir: str, body: Body,
               _params: Mapping[str, str]) -> JsonResponse:
    """Create, edit or delete an author tag, or put tags on a named thing."""
    from world.author_tags import Conflict, update
    try:
        return JsonResponse(update(world_dir, body or {}))
    except Conflict as exc:
        return JsonResponse(error_body(exc), 409)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_relations(_world_id: str, world_dir: str, body: Body,
                    _params: Mapping[str, str]) -> JsonResponse:
    """A tie the author draws, retypes or removes in the web of relations."""
    from world.author_relations import Conflict, update
    try:
        return JsonResponse(update(world_dir, body or {}))
    except Conflict as exc:
        return JsonResponse(error_body(exc), 409)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_roll_tables(_world_id: str, world_dir: str, body: Body,
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.roll_tables import Conflict, update
    try:
        return JsonResponse(update(world_dir, body))
    except Conflict as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except KeyError as exc:
        return JsonResponse({'error': error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def patch_bestiary(_world_id: str, world_dir: str, body: Body,
                   _params: Mapping[str, str]) -> JsonResponse:
    from world.bestiary import Conflict, update
    try:
        return JsonResponse(update(world_dir, body))
    except Conflict as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except KeyError as exc:
        return JsonResponse({'error': error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def patch_hex_keys(_world_id: str, world_dir: str, body: Body,
                   _params: Mapping[str, str]) -> JsonResponse:
    from world.hex_key import Conflict, update
    try:
        return JsonResponse(update(world_dir, body))
    except Conflict as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def patch_campaigns(_world_id: str, world_dir: str, body: Body,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.campaign import ProfileConflict
    from world.campaign_battles import BattleConflict
    from world.campaign_board import BoardConflict
    from world.campaign_starters import StarterConflict
    from world.document_lock import DocumentBusy
    from world.ui_text import error_body
    # An error raised with a world/ui_text Text (the battle log's) carries
    # its message beside the English, for the reader's language.
    try:
        from world.campaign import update_campaigns
        from world.manager import invalidate_search_index
        result = update_campaigns(world_dir, body)
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(result)
    except ProfileConflict as exc:
        return JsonResponse({**error_body(exc), "conflict": {"profile": True, "revision": exc.revision}}, 409)
    except BoardConflict as exc:
        # A board save made from an older read: nothing is written, and the
        # board as it now stands goes back so the change can be put on it.
        return JsonResponse({"error": str(exc),
                             "conflict": {"board": exc.board, "revision": exc.revision}}, 409)
    except BattleConflict as exc:
        # A battle-log change made from an older read: nothing is written.
        return JsonResponse({**error_body(exc, str(exc)),
                             "conflict": {"battles": exc.battles, "revision": exc.revision}}, 409)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)
    except StarterConflict as exc:
        # The world was rebuilt since the starter was previewed: nothing is
        # written, and the client reads the starters again.
        return JsonResponse(error_body(exc, str(exc)), 409)
    except KeyError as exc:
        return JsonResponse(error_body(exc, error_text(exc)), 404)
    except OSError as exc:
        import errno
        if exc.errno == errno.ENOSPC:
            from world.ui_text import Text
            return JsonResponse(error_body(Text("The disk is full. Free some space and save again.")), 507)
        return JsonResponse(error_body(exc), 400)
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc, str(exc)), 400)


def patch_story_pins(world_id: str, world_dir: str, body: Body,
                     _params: Mapping[str, str]) -> JsonResponse:
    """Save a new story pin with the author's words at once (no re-simulation).

    The pin reaches the names, lore and maps at the next rebuild, which the
    author starts when ready (world/override.py add_story_pin).
    """
    from world.jobs import REGISTRY
    from world.override import add_story_pin, unbuilt_story_pins
    from world.world_reproduction import check_submission

    if REGISTRY.running(world_id):
        return JsonResponse(error_body(Text(
            "This world is rebuilding. Add the story pin when the rebuild finishes.")), 409)
    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")
    if str(body.get("active_revision") or "") != revision:
        return JsonResponse({**error_body(Text(
            "This world changed after it was opened. Reload it, then add the story pin.")),
            "active_revision": revision}, 409)
    pin = body.get("pin")
    try:
        check_submission(world_dir, {"custom_pois": [pin] if isinstance(pin, Mapping) else []})
    except ValueError as exc:
        return JsonResponse({**error_body(exc), "reason": "held_world"}, 409)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    try:
        saved = add_story_pin(world_dir, pin)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse({"pin": saved, "active_revision": revision,
                         "unbuilt_story_pins": unbuilt_story_pins(world_dir)})


def patch_story_pin_players(_world_id: str, world_dir: str, body: Body,
                            _params: Mapping[str, str]) -> JsonResponse:
    """Tick or untick one story pin's Players box (no re-simulation)."""
    from world.override import set_story_pin_players
    try:
        return JsonResponse(set_story_pin_players(world_dir, body.get("id"), body.get("show_players")))
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_story_pin_style(_world_id: str, world_dir: str, body: Body,
                          _params: Mapping[str, str]) -> JsonResponse:
    """Choose the icon and colour one story pin is drawn with (no re-simulation)."""
    from world.override import set_story_pin_style
    try:
        return JsonResponse(set_story_pin_style(world_dir, body.get("id"), body.get("icon"),
                                                body.get("colour")))
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_hotspots(_world_id: str, world_dir: str, body: Body,
                   _params: Mapping[str, str]) -> JsonResponse:
    from world.world_hotspots import HotspotConflict, save
    from world.manager import invalidate_search_index
    try:
        result = save(world_dir, body)
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(result)
    except HotspotConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


#: Set on a save whose canon was written but whose derived pages were not all
#: redrawn; the dashboard's fetch wrapper reads ``incomplete`` and says so.
INCOMPLETE_HEADER = "X-CartoVox-Incomplete"


#: Set when a rename moved the world's folder to follow its name:
#: ``"<old id> <new id>"``. The dashboard's fetch wrapper moves the page with
#: it -- its open world, its drafts and every id-keyed browser record
#: (web/world-folder.js) -- before the caller reads the response.
MOVED_HEADER = "X-CartoVox-World-Moved"
#: Set when a rename left the folder where it was; ``folder.folder_kept``
#: says why, in a sentence the dashboard shows.
KEPT_HEADER = "X-CartoVox-Folder-Kept"


def _saved(body: dict) -> JsonResponse:
    """A successful save, flagged when ``body['incomplete']`` lists misses,
    and when a rename moved the world's folder or could not."""
    headers = {}
    if body.get("incomplete"):
        headers[INCOMPLETE_HEADER] = "1"
    else:
        body.pop("incomplete", None)
    folder = body.get("folder") if isinstance(body.get("folder"), dict) else {}
    if folder.get("moved_from"):
        headers[MOVED_HEADER] = f"{folder['moved_from']} {folder['world_id']}"
    elif folder.get("folder_kept"):
        headers[KEPT_HEADER] = "1"
    return JsonResponse(body, headers=headers or None)


def _follow_name(world_id: str, world_dir: str, name_before: Any,
                 body: dict) -> dict:
    """After a save that may have renamed the world, its folder follows.

    world/world_move.py moves it when that is safe and says why not when it
    is not; either answer rides on the response as ``folder``.
    """
    # Never move a ring subfolder inside a ring system as if it were a top-level world.
    if os.path.basename(os.path.dirname(world_dir)) == "rings":
        return body
    name_after = (load_manifest(world_dir) or {}).get("name")
    if not name_after or name_after == name_before:
        return body
    from world.world_move import follow_name
    body["folder"] = follow_name(os.path.dirname(world_dir),
                                 os.path.basename(world_dir))
    return body


def _lore_on_disk(world_dir: str) -> Any:
    """The saved lore before a save re-applies the canon, so the answer can
    carry only the sections the save changed (world/manager.lore_changes)."""
    return read_json(os.path.join(world_dir, "world_lore.json"), {})


def patch_names_batch(_world_id: str, world_dir: str, body: Body,
                      _params: Mapping[str, str]) -> JsonResponse:
    selections = body.get("selections") or []
    if not isinstance(selections, list) or len(selections) > 120:
        return JsonResponse({
            **error_body(Text("Batch selections must be a list of at most 120 names")),
        }, 400)
    try:
        refused = _stale_names(world_dir, body)
        if refused is not None:
            return refused
        result = lock_names(world_dir, selections)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    from world.naming import names_revision
    return _saved({**result, "revision": names_revision(world_dir)})


def _stale_names(world_dir: str, body: Body) -> JsonResponse | None:
    from world.naming import names_revision
    revision = body.get('revision')
    if not isinstance(revision, str) or not revision:
        return JsonResponse(error_body(Text("Reload the names before saving this edit.")), 400)
    if revision != names_revision(world_dir):
        return JsonResponse({**error_body(Text("Names changed in another window or since this world was "
                                               "rebuilt. Review the current names before applying your "
                                               "draft.")),
                             'conflict': {'revision': names_revision(world_dir)}}, 409)
    return None


def _follow_roster(world_dir: str, renamed) -> None:
    """A renamed roster realm or capital renames its roster entry too, or the
    next rebuild would lock the old name back (world/nations.follow_rename)."""
    from world.nations import follow_rename
    for entity_id, selected in renamed:
        try:
            follow_rename(world_dir, entity_id, selected)
        except (OSError, TypeError, ValueError) as exc:
            print(f"Warning: the realm roster did not follow the rename of {entity_id}: {exc}")


def lock_names(world_dir: str, selections: list, *, label: str | None = None,
               regions: Mapping[str, str] | None = None) -> dict:
    """Lock several names at once, the way Rename everything does.

    Each is the ordinary locked name choice (with its meaning) and a lore
    rename, so the codex, gazetteer, labels and exports follow and the
    books' old-name review sees it; ``regions`` renames natural regions
    (id -> name) the same way. Used by the batch route and the Lexicon's
    respelling.
    """
    from world.lore_override import (
        REGION_RENAME_BUCKET, get_lore_overrides, reapply_to_world,
        save_lore_overrides,
    )
    from world.manager import invalidate_search_index, lore_changes
    from world.naming import choose_names

    overrides = get_lore_overrides(world_dir)
    applied = choose_names(world_dir, selections, locked=True)["applied"] if selections else []
    renames = overrides.setdefault("renames", {})
    for selection in applied:
        bucket, feature_id = selection["entity_id"].split(":", 1)
        renames.setdefault(bucket, {})[feature_id] = selection["selected"]
    for region_id, name in (regions or {}).items():
        renames.setdefault(REGION_RENAME_BUCKET, {})[str(region_id)] = str(name)
    save_lore_overrides(world_dir, overrides)
    _follow_roster(world_dir, [(row["entity_id"], row["selected"]) for row in applied])
    incomplete: list[str] = []
    before = _lore_on_disk(world_dir)
    changes = lore_changes(before, reapply_to_world(world_dir, incomplete=incomplete))
    count = len(applied) + len(regions or {})
    record_revision(
        world_dir, kind="name_choice",
        label=label or Text("Locked {count} name alternatives", count=count),
        resolved_config=read_json(
            os.path.join(world_dir, "world_config.json"), {}),
        extra={"name_count": count},
    )
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return {"applied": applied, "lore_changes": changes, "incomplete": incomplete}


def patch_lexicon(_world_id: str, world_dir: str, body: Body,
                  _params: Mapping[str, str]) -> JsonResponse:
    """One change to a tongue's dictionary (world/lexicon.py).

    ``action`` meaning / restore / lock / unlock / add / remove changes the
    lexicon only. ``respell`` with ``preview: true`` says which names would
    change and writes nothing; without it the root is respelled and the
    names built on it are locked under their new spelling (``skip`` lists
    names to leave as they are), through :func:`lock_names`. ``import``
    previews or applies a CSV, TSV or JSON word list to one tongue.
    ``shipped`` (with ``tongue``) adds a tongue CartoVox ships, such as
    Enochian, to the world's tongues; ``define`` adds one of the author's own.
    """
    from world import lexicon
    body = body or {}
    action = str(body.get("action") or "").strip().lower()
    family = str(body.get("family") or "")
    try:
        if action == "shipped":
            # One click: a language CartoVox ships joins the world's tongues
            # with its whole dictionary (world/shipped_tongues.py).
            added = lexicon.add_shipped_tongue(world_dir, body.get("tongue"))
            return JsonResponse({"shipped": added, "lexicon": lexicon.lexicon_view(world_dir)})
        if action == "define":
            if body.get("preview"):
                return JsonResponse({"names": lexicon.tongue_names(world_dir, body.get("tongue"))})
            defined = lexicon.define_tongue(world_dir, body.get("tongue"))
            return JsonResponse({"defined": defined, "lexicon": lexicon.lexicon_view(world_dir)})
        if action == "import":
            text = body.get("text")
            if not isinstance(text, str):
                return JsonResponse({"error": "text is required"}, 400)
            fmt = str(body.get("format") or "auto").strip().lower()
            filename = str(body.get("filename") or "")
            on_duplicate = str(body.get("on_duplicate") or "update").strip().lower()
            if body.get("preview"):
                return JsonResponse({
                    "plan": lexicon.import_plan(
                        world_dir, family, text,
                        fmt=fmt, filename=filename, on_duplicate=on_duplicate),
                })
            result = lexicon.apply_import(
                world_dir, family, text,
                fmt=fmt, filename=filename, on_duplicate=on_duplicate)
            return JsonResponse({
                "imported": result,
                "lexicon": lexicon.lexicon_view(world_dir),
            })
        if action == "respell":
            if body.get("preview"):
                return JsonResponse({"plan": lexicon.respell_plan(
                    world_dir, family, body.get("root"), body.get("form"))})
            skip = body.get("skip") or []
            if not isinstance(skip, list):
                return JsonResponse({"error": "skip must be a list of names"}, 400)
            plan = lexicon.respell(world_dir, family, body.get("root"), body.get("form"), skip,
                                   plan_token=body.get("plan_token"))
            renamed = None
            if plan["selections"] or plan["regions"]:
                renamed = lock_names(
                    world_dir, plan["selections"], regions=plan["regions"],
                    label=(f"Respelled {plan['from'].title()} as {plan['to'].title()}: "
                           f"{len(plan['selections']) + len(plan['regions'])} names"))
            return _saved({"plan": {key: plan[key] for key in (
                "family", "root", "from", "to", "renames", "counts")},
                "renamed": len(plan["selections"]) + len(plan["regions"]),
                "lexicon": lexicon.lexicon_view(world_dir),
                "incomplete": (renamed or {}).get("incomplete") or []})
        change = lexicon.edit(world_dir, body)
        return JsonResponse({"change": change, "lexicon": lexicon.lexicon_view(world_dir)})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except lexicon.Conflict as exc:
        return JsonResponse(error_body(exc), 409)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_name(_world_id: str, world_dir: str, body: Body,
               _params: Mapping[str, str]) -> JsonResponse:
    entity_id = str(body.get("entity_id", ""))
    selected = str(body.get("selected", "")).strip()
    if ":" not in entity_id or not selected:
        return JsonResponse(
            {"error": "entity_id and selected name are required"}, 400)

    from world.lore_override import (
        get_lore_overrides, reapply_to_world, save_lore_overrides,
    )
    from world.manager import invalidate_search_index, lore_changes
    from world.naming import choose_name, load_name_choices, write_name_registry

    try:
        refused = _stale_names(world_dir, body)
        if refused is not None:
            return refused
        overrides = get_lore_overrides(world_dir)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    # An author's meaning travels with the name; absent, a suggested
    # alternative brings its own and any other new name has none.
    meaning = body.get("meaning") if "meaning" in body else None
    # The year it took this name, dated as a Chronicle rename is; blank clears it.
    from world.naming import clean_since_year
    try:
        since_year = clean_since_year(body.get("since_year")) if "since_year" in body else None
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    choice = choose_name(
        world_dir, entity_id, selected, body.get("locked", True),
        meaning=None if meaning is None else str(meaning), since_year=since_year,
        language=str(body.get("language") or "") or None)
    bucket, feature_id = entity_id.split(":", 1)
    overrides.setdefault("renames", {}).setdefault(
        bucket, {})[feature_id] = selected
    save_lore_overrides(world_dir, overrides)
    _follow_roster(world_dir, [(entity_id, selected)])
    incomplete: list[str] = []
    before = _lore_on_disk(world_dir)
    changes = lore_changes(before, reapply_to_world(world_dir, incomplete=incomplete))
    summary = read_json(
        os.path.join(world_dir, "world_summary.json"), {}) or {}
    write_name_registry(
        world_dir, summary.get("names") or {},
        int((load_manifest(world_dir) or {}).get("seed") or 0))
    # reapply_to_world marks the drawn labels stale when a name in them
    # changed, as it does for Rename everything and the Lore editor. A new
    # meaning for the same name is not in the ink, so it leaves them current.
    record_revision(
        world_dir, kind="name_choice", label=Text("Locked {name}", name=selected),
        resolved_config=read_json(
            os.path.join(world_dir, "world_config.json"), {}),
    )
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    from world.naming import names_revision
    return _saved({"choice": choice, "lore_changes": changes,
                   "revision": names_revision(world_dir),
                   "incomplete": incomplete})


def _stale_lore(world_dir: str, body: Body,
                conflict: Mapping[str, Any] | None = None) -> JsonResponse | None:
    """Refuse a lore save made from an older read of the overrides.

    The Lore editor, the catalogue, the market and nation editors and the
    describe sheets each hold a copy of the one overrides document. A save
    names the ``revision`` it read; when the document has moved on since,
    the answer is 409 with the current overrides and revision, the way the
    manuscript answers a stale chapter, and nothing is written. A save that
    names no revision is refused rather than taken as fresh. The routes run
    under the project's document lock, so the check and the write are one
    step.
    """
    from world.lore_override import get_lore_overrides, lore_overrides_revision

    held = lore_overrides_revision(world_dir)
    current = get_lore_overrides(world_dir)
    revision = body.get("revision")
    if not isinstance(revision, str) or not revision:
        return JsonResponse(error_body(Text("This save did not say which saved lore it changes. Reload the "
                                            "lore and make the edit again.")), 400)
    if revision != held:
        return JsonResponse({
            **error_body(Text("The lore changed in another window or editor since this one read it.")),
            "conflict": {"overrides": current, "revision": held, **(conflict or {})},
        }, 409)
    return None


def patch_lore_overrides(_world_id: str, world_dir: str, body: Body,
                         _params: Mapping[str, str]) -> JsonResponse:
    overrides = body.get("overrides")
    # A whole-document save over a file that cannot be read would replace
    # the author's canon with whatever the browser happened to hold. Refuse
    # until the file on disk is readable again.
    try:
        refused = _stale_lore(world_dir, body)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    if refused is not None:
        return refused
    if not isinstance(overrides, dict):
        return JsonResponse(error_body(Text("Send the whole overrides document")), 400)
    return _save_canon(_world_id, world_dir, overrides)


def merge_lore_patch(current: Mapping[str, Any], patch: Mapping[str, Any]) -> dict:
    """``patch`` folded into ``current`` the way the describe sheet folds it
    (web/codex-bulk-describe.js merge): bucket, then entry, then field, and
    one level further for a nested field such as a ruler's."""
    out = dict(current or {})
    for bucket, entries in patch.items():
        if not isinstance(entries, dict):
            raise ValueError(f"{bucket} must be an object")
        kept = dict(out.get(bucket) or {})
        for key, fields in entries.items():
            if not isinstance(fields, dict):
                kept[key] = fields
                continue
            before = kept.get(key)
            after = dict(before) if isinstance(before, dict) else {}
            for field, value in fields.items():
                if isinstance(value, dict):
                    prior = after.get(field)
                    after[field] = {**(prior if isinstance(prior, dict) else {}), **value}
                else:
                    after[field] = value
            kept[key] = after
        out[bucket] = kept
    return out


def patch_lore_overrides_merge(_world_id: str, world_dir: str, body: Body,
                               _params: Mapping[str, str]) -> JsonResponse:
    """Save edits a closing window or a page going away still held.

    Such a page cannot read the overrides, merge and write them back before
    it is gone, so it sends only its edits and they are merged here into
    what the project holds, under the same document lock. No revision is
    named: the edits name their own fields, and merging them onto the
    newest overrides is what a stale save's retry would have done.
    """
    from world.lore_override import get_lore_overrides

    patch = body.get("patch")
    if not isinstance(patch, dict):
        return JsonResponse(error_body(Text("Send the edits to merge")), 400)
    try:
        merged = merge_lore_patch(get_lore_overrides(world_dir), patch)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    return _save_canon(_world_id, world_dir, merged)


def _save_canon(world_id: str, world_dir: str, overrides: dict) -> JsonResponse:
    """Write a whole overrides document, apply it to the world and take the
    canon edit revision; the answer names the revision the next save names.
    The cycle collector is held off throughout (world/allocator.py
    ``collection_paused``), as it is for the reapply itself."""
    from world.allocator import collection_paused
    with collection_paused():
        return _save_canon_paused(world_id, world_dir, overrides)


def _save_canon_paused(world_id: str, world_dir: str, overrides: dict) -> JsonResponse:
    from world.lore_override import (
        get_lore_overrides, lore_overrides_revision, reapply_to_world,
        save_lore_overrides,
    )
    from world.manager import invalidate_search_index, lore_changes

    name_before = (load_manifest(world_dir) or {}).get("name")
    try:
        previous = get_lore_overrides(world_dir)
        save_lore_overrides(world_dir, overrides)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    # The document as saved (defaults filled, prices cleaned), with the
    # revision the editor's next save must name.
    saved = get_lore_overrides(world_dir)
    revision = lore_overrides_revision(world_dir)
    incomplete: list[str] = []
    before = _lore_on_disk(world_dir)
    released = {}
    if previous.get("renames") and previous["renames"] != saved.get("renames"):
        released["previous_overrides"] = previous
    changes = lore_changes(before, reapply_to_world(
        world_dir, incomplete=incomplete, **released))
    record_revision(
        world_dir, kind="canon_edit", label="Lore and canon edit",
        resolved_config=read_json(
            os.path.join(world_dir, "world_config.json"), {}),
    )
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    # "Rename the whole world" is a canon edit; the folder follows the name.
    return _saved(_follow_name(
        world_id, world_dir, name_before,
        {"overrides": saved, "revision": revision, "lore_changes": changes,
         "incomplete": incomplete}))


def patch_nation_colour(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Give a nation the author's colour, or hand it back to the palette.

    ``value`` is the realm's number on the realm map and ``colour`` is
    ``#rrggbb`` (``null`` clears it). An instant edit: it is a lore edit
    (world/nations.set_colour) that the realm maps read the next time they
    are drawn; nothing is simulated and no revision is taken, so edits
    waiting for a rebuild stay valid. Like every lore save it names the
    lore ``revision`` it read; a stale one answers 409 with the nation's
    colour as it now stands, so the panel can tell a colour changed in
    another window from an edit elsewhere in the lore.
    """
    from world.lore_override import get_lore_overrides, lore_overrides_revision
    from world.nations import colour_key, set_colour

    try:
        value = int(body.get("value"))
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("Choose a nation by its number")), 400)
    try:
        own = ((get_lore_overrides(world_dir).get("realms") or {})
               .get(colour_key(world_dir, value)) or {})
        own = own.get("colour") if isinstance(own, dict) else None
        refused = _stale_lore(world_dir, body, {
            "author_colour": str(own).lower() if own else None})
        if refused is not None:
            return refused
        result = set_colour(world_dir, value, body.get("colour"))
        return JsonResponse({**result, "revision": lore_overrides_revision(world_dir)})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_nation_powers(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Set a generated nation's strength, naval reach and natural borders.

    ``value`` is the realm's number on the realm map and ``powers`` the three
    (all at 1, or ``null``, clears them). Saved as a lore edit
    (world/nations.set_powers) that the next rebuild of the peoples grows the
    nation with; nothing is simulated now and no revision is taken. Like
    every lore save it names the lore ``revision`` it read; a stale one
    answers 409 with the nation's saved values, so the panel can tell a
    change made in another window from an edit elsewhere in the lore.
    """
    from world.lore_override import get_lore_overrides, lore_overrides_revision
    from world.nations import set_powers

    try:
        value = int(body.get("value"))
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("Choose a nation by its number")), 400)
    try:
        own = (get_lore_overrides(world_dir).get("realm_powers") or {}).get(f"C{value + 1}")
        refused = _stale_lore(world_dir, body, {"powers": own if isinstance(own, dict) else None})
        if refused is not None:
            return refused
        result = set_powers(world_dir, value, body.get("powers") or {})
        return JsonResponse({**result, "revision": lore_overrides_revision(world_dir)})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_nation_tongue(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Choose the language a nation speaks, and a second one in part of it.

    ``value`` is the realm's number on the realm map and ``tongue`` is
    ``{"family", "also", "share"}`` (``null`` lets the land choose again).
    Saved as a lore edit (world/nations.set_tongue) that the next rebuild of
    the names draws the nation's places in; nothing is simulated now and no
    revision is taken. Like every lore save it names the lore ``revision``
    it read; a stale one answers 409 with the nation's saved choice.
    """
    from world.lore_override import get_lore_overrides, lore_overrides_revision
    from world.nations import set_tongue, tongues_pending

    try:
        value = int(body.get("value"))
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("Choose a nation by its number")), 400)
    try:
        own = (get_lore_overrides(world_dir).get("realm_tongues") or {}).get(f"C{value + 1}")
        refused = _stale_lore(world_dir, body, {"tongue": own if isinstance(own, dict) else None})
        if refused is not None:
            return refused
        result = set_tongue(world_dir, value, body.get("tongue"))
        return JsonResponse({**result, "pending": tongues_pending(world_dir),
                             "revision": lore_overrides_revision(world_dir)})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_manuscript(_world_id: str, world_dir: str, body: Body,
                     _params: Mapping[str, str]) -> JsonResponse:
    """One authored manuscript command; a stale save answers 409 with the
    current text rather than overwriting it."""
    from world.manager import invalidate_search_index
    from world.manuscript import (
        ManuscriptConflict, ManuscriptNotFound, update_manuscript,
    )

    try:
        result = update_manuscript(world_dir, body)
    except ManuscriptConflict as exc:
        return JsonResponse({**error_body(exc), "conflict": exc.current}, 409)
    except ManuscriptNotFound as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return JsonResponse(result)


def patch_weather_sheet(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Save this world's chosen year of weather, or forget it."""
    from world.weather_sheet import update_weather_sheet
    try:
        return JsonResponse(update_weather_sheet(world_dir, body or {}))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_atlas_labels(_world_id: str, world_dir: str, body: Body,
                       _params: Mapping[str, str]) -> JsonResponse:
    """One lettering edit from the Atlas screen (world/atlas_label_edits.py).

    Saved at once; the named plates read as needing their labels refreshed
    until they are redrawn (world/atlas_freshness.py), which is what puts the
    edit on the sheets, the exports and the bound atlas.
    """
    from world import atlas_label_edits
    try:
        doc = atlas_label_edits.apply_change(atlas_label_edits.load(world_dir), body)
        saved = atlas_label_edits.save(world_dir, doc)
    except ValueError as exc:
        return JsonResponse(error_body(Text("The lettering edit could not be read: {error}",
                                            error=str(exc))), 400)
    except OSError as exc:
        return JsonResponse(error_body(Text("The lettering edit could not be saved: {error}",
                                            error=str(exc))), 500)
    return JsonResponse({"edits": saved,
                         "order": atlas_label_edits.pass_order(saved["categories"])})


def patch_atlas_plate_edits(_world_id: str, world_dir: str, body: Body,
                            _params: Mapping[str, str]) -> JsonResponse:
    """One plate edit from the Atlas screen (world/atlas_plate_edits.py).

    Saved at once; the plate reads as needing a redraw until it is drawn
    again (world/atlas_freshness.py), which puts the edit on the sheet, its
    exports and the bound atlas. Deleting a plate the author added puts its
    sheets aside; a generated plate is only left out, so it can come back.
    """
    from world import atlas_plate_edits
    change = dict(body or {})
    try:
        if "duplicate" in change:
            stem = atlas_plate_edits.plate_stem(change["duplicate"])
            record = atlas_plate_edits.plate_records(world_dir).get(stem) or {}
            change["from"] = {"title": atlas_plate_edits.title_for(
                                  atlas_plate_edits.load(world_dir), stem) or record.get("title"),
                              "region": record.get("planned_region") or record.get("region"),
                              "kind": record.get("kind"), "mode": record.get("mode")}
        doc, made = atlas_plate_edits.apply_change(atlas_plate_edits.load(world_dir), change)
        saved = atlas_plate_edits.save(world_dir, doc)
        if "remove" in change and atlas_plate_edits.is_added(str(change["remove"])):
            atlas_plate_edits.retire_plate(world_dir, str(change["remove"]))
    except ValueError as exc:
        return JsonResponse(error_body(Text("The plate edit could not be read: {error}",
                                            error=str(exc))), 400)
    except OSError as exc:
        return JsonResponse(error_body(Text("The plate edit could not be saved: {error}",
                                            error=str(exc))), 500)
    return JsonResponse({"edits": saved, **made})


def patch_presentation(_world_id: str, world_dir: str, body: Body,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Save independent projection, map-color, river and grid-line choices for this world."""
    from world.presentation import (POLYHEDRAL_TURNS, PROJECTIONS, describe,
                                    projection_options, save_presentation,
                                    viewing_projection)
    from world.map_appearance import MAP_STYLES, style_options
    from world.planet_palette import LABELS as PLANET_PALETTES, options as planet_palette_options
    updates = {}
    if "map_style" in body:
        style = str(body["map_style"]).strip().lower()
        if style not in MAP_STYLES:
            return JsonResponse(error_body(Text("Unknown map style")), 400)
        updates["map_style"] = style
    if "planet_palette" in body:
        palette = body["planet_palette"]
        if not isinstance(palette, str) or palette not in PLANET_PALETTES:
            return JsonResponse(error_body(Text("Unknown planet palette")), 400)
        updates["planet_palette"] = palette
    if "map_names" in body:
        from world.map_name_style import clean as clean_names
        try:
            updates["map_names"] = clean_names(body["map_names"])
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
    if "shallows" in body:
        from world.map_appearance import SHALLOWS
        shallows = str(body["shallows"]).strip().lower()
        if shallows not in SHALLOWS:
            return JsonResponse(error_body(Text("Unknown coastal shallows")), 400)
        updates["shallows"] = shallows
    if "rivers" in body:
        # Whether the maps draw the rivers: true or false, nothing else, so a
        # typo cannot quietly hide them.
        if not isinstance(body["rivers"], bool):
            return JsonResponse(error_body(Text("Rivers must be true or false")), 400)
        updates["rivers"] = body["rivers"]
    requested = str((body or {}).get("projection") or "").strip().lower().replace("_", "-")
    if requested and requested not in PROJECTIONS:
        return JsonResponse({**error_body(Text("Unknown projection")),
                             "options": projection_options()}, 400)
    if "projection" in body:
        updates["projection"] = requested
    if "dymaxion_net" in body:
        from world.dymaxion import valid
        if not valid(body["dymaxion_net"]):
            return JsonResponse(error_body(Text("Invalid Dymaxion net")), 400)
        updates["dymaxion_net"] = body["dymaxion_net"]
    if "polyhedral_turn" in body:
        # How the polyhedral map is turned: a corner on each pole, or the
        # turn whose cuts cross the least of this world's land.
        turn = str(body["polyhedral_turn"] or "").strip().lower()
        if turn not in POLYHEDRAL_TURNS:
            return JsonResponse(error_body(Text("The polyhedral map is turned pole up or for the fewest cuts")), 400)
        updates["polyhedral_turn"] = turn
    if "central_meridian" in body:
        # The meridian a flat World map is opened about: degrees, or "ocean"
        # for the one whose seam crosses the least of this world's land.
        value = body["central_meridian"]
        if value == "ocean":
            from world.presentation import world_ocean_meridian
            found = world_ocean_meridian(world_dir)
            if found is None:
                return JsonResponse(error_body(Text("This world has no saved land to find an ocean in")), 400)
            updates["central_meridian"] = found["central_meridian"]
        elif (isinstance(value, bool) or not isinstance(value, (int, float))
              or not math.isfinite(value) or abs(value) > 180.0):
            return JsonResponse(error_body(Text("The central meridian is a longitude from -180 to 180 degrees")), 400)
        else:
            updates["central_meridian"] = value
    if "graticule" in body:
        # The grid's marked lines: the world's parallels and the author's
        # own, the whole set each time (world/presentation.py checks it).
        from world.presentation import clean_graticule
        try:
            clean_graticule(body["graticule"])
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
        updates["graticule"] = body["graticule"]
    if "realm_palette" in body:
        from world.colour_ramps import clean_realm_palette_id, find as find_ramp
        try:
            palette_id = clean_realm_palette_id(body["realm_palette"])
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
        if palette_id and palette_id != "default":
            ramp = find_ramp(world_dir, palette_id)
            if not ramp or ramp.get("kind") != "realms":
                return JsonResponse(error_body(Text("Unknown realm palette")), 400)
        updates["realm_palette"] = "" if palette_id == "default" else palette_id
    try:
        current = save_presentation(world_dir, updates)
    except OSError as exc:
        return JsonResponse(error_body(exc), 400)
    from world.colour_ramps import realm_palettes
    from world.map_appearance import shallows_options
    return JsonResponse({**current,
                         "projection_detail": describe(viewing_projection(world_dir, current)),
                         "options": projection_options(), "style_options": style_options(),
                         "shallows_options": shallows_options(),
                         "planet_palette_options": planet_palette_options(),
                         "realm_palette_options": realm_palettes(world_dir)})


def patch_trade_preview(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    from world.trade_preview import discard
    if body.get("action") == "discard" and discard(world_dir, body.get("run_id")):
        return JsonResponse({"discarded": True})
    return JsonResponse(error_body(Text("Check the trade settings.")), 409)


def patch_history_calendar(_world_id: str, world_dir: str, body: Body,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Keep how the history's years are written (world/calendar_eras.py);
    no eras forgets it."""
    from world.calendar_eras import CalendarErasConflict, save
    from world.document_lock import DocumentBusy
    try:
        saved = save(world_dir, body or {})
    except (DocumentBusy, CalendarErasConflict) as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    # The codex vault's Sky pages date their Chronicle events in this
    # calendar; a built vault's pages are rewritten (its chart is not).
    from world.sky_lore import VAULT_DIR, write_vault_pages
    if os.path.isdir(os.path.join(world_dir, "codex", "_generated", VAULT_DIR)):
        write_vault_pages(world_dir, pages_only=True)
    return JsonResponse(saved)


def patch_history_pins(_world_id: str, world_dir: str, body: Body,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Replace the world's Living History pins (the whole list, validated)."""
    from world.living_history import save_pins_request
    try:
        return JsonResponse(save_pins_request(world_dir, body))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_world(world_id: str, _world_dir: str, body: Body,
                _params: Mapping[str, str]) -> JsonResponse:
    from world.manager import update_world

    name_before = (load_manifest(_world_dir) or {}).get("name")
    try:
        result = update_world(os.path.basename(_world_dir), body)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    if result:
        result = _follow_name(world_id, _world_dir, name_before, result)
        folder = result.get("folder") or {}
        if folder.get("moved_from"):
            # The Library entry as the world now is, under its new id.
            from world.manager import get_world
            entry = get_world(folder["world_id"]) or {}
            result = {**entry, "folder": folder,
                      **({"incomplete": result["incomplete"]}
                         if result.get("incomplete") else {})}
        return _saved(result)
    return JsonResponse(error_body(Text("World not found")), 404)


def patch_multitrack_timeline(_world_id: str, world_dir: str, body: Body,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Add or remove author causal links on the multi-track timeline."""
    from world.multitrack_timeline import update_links
    try:
        return JsonResponse(update_links(world_dir, body))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_manuscript_beta_docx(_world_id: str, world_dir: str, body: Body,
                               _params: Mapping[str, str]) -> JsonResponse:
    """Import a returned beta-reader .docx with tracked changes and comments."""
    from world.manuscript.docx_roundtrip import import_beta_docx_request
    try:
        return JsonResponse(import_beta_docx_request(world_dir, body))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_culture_tree(_world_id: str, world_dir: str, body: Body,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Add, hide, restore or remove a culture or a sub-language
    (world/culture_tree.py). The generated lore is left as it was."""
    from world.culture_tree import change
    from world.ui_text import sidecars

    try:
        return JsonResponse(sidecars(change(world_dir, body or {})))
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_tongue_studio(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    """One change from a tongue's script and grammar studio
    (world/tongue_studio.py change): a redrawn sign, the grammar, imagined
    daughters, a preview of unsaved tables, or the font added to Your fonts."""
    from world.tongue_studio import change
    from world.ui_text import language
    body = body or {}
    try:
        return JsonResponse(change(world_dir, str(body.get("tongue") or ""), body,
                                   language(str(body.get("lang") or "en"))))
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_vector_edits(_world_id: str, world_dir: str, body: Body,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Save, undo, redo, or reset direct vector edits with snapping and live area/pop."""
    from world.vector_edits import update_vectors
    try:
        return JsonResponse(update_vectors(world_dir, body))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_tokens(_world_id: str, world_dir: str, body: Body,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Save or delete a composed token/medallion, or upload an EXIF-stripped portrait."""
    from world import token_composer
    try:
        action = str((body or {}).get("action") or "save").strip().lower()
        if action == "upload_portrait":
            return JsonResponse(token_composer.upload_portrait(world_dir, body.get("data")))
        if action == "delete":
            return JsonResponse(token_composer.delete_token(world_dir, body.get("id")))
        if action == "save":
            return JsonResponse(token_composer.save_token(world_dir, body.get("token") or body))
        raise ValueError(Text("Unknown token composer action."))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_waterworks(_world_id: str, world_dir: str, body: Body,
                     _params: Mapping[str, str]) -> JsonResponse:
    """Rename a saved canal or dam (world/dams.py rename_waterwork)."""
    from world.dams import rename_waterwork
    action = str((body or {}).get("action") or "rename").strip().lower()
    if action != "rename":
        return JsonResponse(error_body(Text("Unknown waterworks action.")), 400)
    try:
        return JsonResponse(rename_waterwork(world_dir, body.get("id") or "", body.get("name") or ""))
    except LookupError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def _patch_ring_system(world_id: str, world_dir: str, body: Body,
                       params: Mapping[str, str]) -> JsonResponse:
    from studio_routes.flat_worlds import patch_ring_system
    return patch_ring_system(world_id, world_dir, body, params)


WORLD_MUTATION_ROUTES = (
    _world_route("/api/worlds/{world_id}/underworld-edits", "underworld-edits",
                 put_underworld_edits, method="PUT"),
    _world_route("/api/worlds/{world_id}/wildlife", "wildlife", patch_wildlife),
    _world_route("/api/worlds/{world_id}/food-web", "food-web", patch_food_web),
    _world_route('/api/worlds/{world_id}/map-measurements', 'map-measurements', patch_map_measurements),
    _world_route('/api/worlds/{world_id}/colour-ramps', 'colour-ramps', patch_colour_ramps),
    _world_route('/api/worlds/{world_id}/furniture-designs', 'furniture-designs', patch_furniture_designs),
    _world_route('/api/worlds/{world_id}/style-pack', 'style-pack', patch_style_pack),
    _world_route('/api/worlds/{world_id}/vector-edits', 'vector-edits', patch_vector_edits),
    _world_route('/api/worlds/{world_id}/roll-tables', 'roll-tables', patch_roll_tables),
    _world_route('/api/worlds/{world_id}/drawn-relations', 'drawn-relations', patch_relations),
    _world_route('/api/worlds/{world_id}/tags', 'tags', patch_tags),
    _world_route('/api/worlds/{world_id}/family-tree', 'family-tree', patch_family_chart),
    _world_route('/api/worlds/{world_id}/family-tree/gedcom', 'family-tree/gedcom', patch_family_gedcom),
    _world_route('/api/worlds/{world_id}/dynasty', 'dynasty', patch_dynasty),
    _world_route('/api/worlds/{world_id}/tokens', 'tokens', patch_tokens),
    _world_route('/api/worlds/{world_id}/multitrack-timeline', 'multitrack-timeline', patch_multitrack_timeline),
    _world_route('/api/worlds/{world_id}/given-names', 'given-names', patch_given_names),
    _world_route("/api/worlds/{world_id}/historical-map", "historical-map",
                 patch_historical_map),
    _world_route("/api/worlds/{world_id}/history/trade", "history/trade", patch_trade_preview),
    _world_route("/api/worlds/{world_id}/history/pins", "history/pins", patch_history_pins),
    _world_route("/api/worlds/{world_id}/history/calendar", "history/calendar", patch_history_calendar),
    _world_route("/api/worlds/{world_id}/regional-projects",
                 "regional-projects", patch_regional_projects),
    _world_route('/api/worlds/{world_id}/campaigns/invite', 'campaigns/invite', patch_campaign_invite),
    _world_route("/api/worlds/{world_id}/campaigns", "campaigns",
                 patch_campaigns),
    _world_route('/api/worlds/{world_id}/hex-keys', 'hex-keys', patch_hex_keys),
    _world_route('/api/worlds/{world_id}/bestiary', 'bestiary', patch_bestiary),
    _world_route("/api/worlds/{world_id}/hotspots", "hotspots", patch_hotspots),
    _world_route("/api/worlds/{world_id}/story-pins/players", "story-pins/players",
                 patch_story_pin_players),
    _world_route("/api/worlds/{world_id}/story-pins/style", "story-pins/style",
                 patch_story_pin_style),
    _world_route("/api/worlds/{world_id}/story-pins", "story-pins", patch_story_pins),
    _world_route("/api/worlds/{world_id}/names/batch", "names/batch",
                 patch_names_batch),
    _world_route("/api/worlds/{world_id}/names", "names", patch_name),
    _world_route("/api/worlds/{world_id}/lexicon", "lexicon", patch_lexicon),
    _world_route("/api/worlds/{world_id}/culture-tree", "culture-tree", patch_culture_tree),
    _world_route("/api/worlds/{world_id}/tongues/studio", "tongues/studio", patch_tongue_studio),
    _world_route("/api/worlds/{world_id}/lore_overrides", "lore_overrides",
                 patch_lore_overrides),
    _world_route("/api/worlds/{world_id}/lore_overrides/merge", "lore_overrides/merge",
                 patch_lore_overrides_merge),
    _world_route("/api/worlds/{world_id}/nation-colour", "nation-colour",
                 patch_nation_colour),
    _world_route("/api/worlds/{world_id}/nation-powers", "nation-powers",
                 patch_nation_powers),
    _world_route("/api/worlds/{world_id}/nation-tongue", "nation-tongue",
                 patch_nation_tongue),
    _world_route("/api/worlds/{world_id}/manuscript/beta-docx", "manuscript/beta-docx",
                 patch_manuscript_beta_docx),
    _world_route("/api/worlds/{world_id}/manuscript", "manuscript",
                 patch_manuscript),
    _world_route("/api/worlds/{world_id}/weather-year/sheet",
                 "weather-year/sheet", patch_weather_sheet),
    _world_route("/api/worlds/{world_id}/observatory/constellations/lore",
                 "observatory/constellations/lore", patch_constellation_lore),
    _world_route("/api/worlds/{world_id}/observatory/constellations",
                 "observatory/constellations", patch_constellations),
    _world_route("/api/worlds/{world_id}/observatory/neighbourhood", "observatory/neighbourhood",
                 patch_neighbourhood),
    _world_route("/api/worlds/{world_id}/observatory", "observatory", patch_observatory),
    _world_route("/api/worlds/{world_id}/body-maps", "body-maps", patch_body_maps),
    _world_route("/api/worlds/{world_id}/calendars", "calendars", patch_calendars),
    _world_route("/api/worlds/{world_id}/presentation", "presentation",
                 patch_presentation),
    _world_route("/api/worlds/{world_id}/atlas-labels", "atlas-labels",
                 patch_atlas_labels),
    _world_route("/api/worlds/{world_id}/atlas-plate-edits", "atlas-plate-edits",
                 patch_atlas_plate_edits),
    _world_route("/api/worlds/{world_id}/waterworks", "waterworks",
                 patch_waterworks),
    _world_route("/api/worlds/{world_id}/ring-system", "ring-system",
                 _patch_ring_system),
    _world_route("/api/worlds/{world_id}", None, patch_world),
)


def dispatch_world_mutation_route(
    method: str,
    path: str,
    *,
    body: Body | None,
    worlds_root: str,
) -> JsonResponse | None:
    """Dispatch a synchronous world mutation, or return None."""

    for route in WORLD_MUTATION_ROUTES:
        if route.method != method:
            continue
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params["world_id"]
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        return route.adapter(world_id, world_dir, body or {}, params)
    return None
