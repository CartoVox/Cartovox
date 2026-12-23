"""Synchronous saved-world POST actions that answer inside the request."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
import math
import os
import re
import tempfile
from typing import Any
import zipfile

from studio_routes.empire_sim import post_empire_lore
from studio_routes.parsers import (
    BinaryResponse, FileResponse, JsonResponse, RouteResponse, error_text,
)
from studio_routes.request import resolve_world_directory
from studio_routes.world_read_common import Query, document_snapshot_read
from world.manifest import atomic_write_json, read_json


Body = Mapping[str, Any]
Context = Mapping[str, Callable[..., Any]]
RouteAdapter = Callable[[str, str, Body, Context], RouteResponse]


@dataclass(frozen=True)
class WorldActionRoute:
    """One synchronous POST rooted at a validated saved world."""

    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str, adapter: RouteAdapter) -> WorldActionRoute:
    return WorldActionRoute(
        pattern,
        re.compile(rf"^/api/worlds/(?P<world_id>[^/]+)/{re.escape(suffix)}$"),
        adapter)


def post_publication(_world_id, world_dir, body, _context):
    from world.publication_work import status
    action = body.get('action')
    if action not in ('pause', 'resume', 'stop-refining'):
        return JsonResponse(error_body(Text("Choose whether to pause or resume writing.")), 400)
    return JsonResponse(status(world_dir, action))


def post_flags_preview(_world_id: str, _world_dir: str, body: Body,
                       _context: Context) -> RouteResponse:
    from world import flags
    from studio_routes.parsers import BinaryResponse
    try:
        spec = flags.clean_spec(body.get("spec"))
        if body.get("format") == "png":
            return BinaryResponse(flags.png(spec), "image/png")
        return JsonResponse({"valid": True, "spec": spec, "svg": flags.svg(spec)})
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def post_lexicon_rename_preview(_world_id: str, world_dir: str, body: Body,
                                 _context: Context) -> JsonResponse:
    """Preview renaming every generated name in a tongue with its current roots."""
    from world import lexicon
    from world.ui_text import Text
    try:
        family = str((body or {}).get("family") or (body or {}).get("tongue") or "").strip()
        plan = lexicon.rename_plan(world_dir, family)
        return JsonResponse(sidecars({"plan": plan, "plan_token": plan["plan_token"]}))
    except lexicon.Conflict as exc:
        return JsonResponse(error_body(exc), 409)
    except KeyError as exc:
        detail = exc.args[0] if exc.args else exc
        if isinstance(detail, Text):
            return JsonResponse(error_body(detail), 404)
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_lexicon_rename_apply(_world_id: str, world_dir: str, body: Body,
                               _context: Context) -> JsonResponse:
    """Apply a previewed bulk rename of one tongue's generated names."""
    from world import lexicon
    from world.ui_text import Text
    try:
        family = str((body or {}).get("family") or (body or {}).get("tongue") or "").strip()
        token = (body or {}).get("plan_token")
        if token is None:
            token = (body or {}).get("token")
        result = lexicon.rename_apply(world_dir, family, token)
        result["lexicon"] = lexicon.lexicon_view(world_dir)
        from world.naming import names_revision
        result["revision"] = names_revision(world_dir)
        return JsonResponse(sidecars(result))
    except lexicon.Conflict as exc:
        return JsonResponse(error_body(exc), 409)
    except KeyError as exc:
        detail = exc.args[0] if exc.args else exc
        if isinstance(detail, Text):
            return JsonResponse(error_body(detail), 404)
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_arms_preview(_world_id: str, _world_dir: str, body: Body,
                      _context: Context) -> RouteResponse:
    """Draw an author's arms design, or say which rule it breaks.

    A design heraldry does not allow is a normal answer while an author is
    choosing, not a failed request: it comes back as ``valid: false`` and the
    reason.
    """
    from world import heraldry
    try:
        if body.get("action") in ("random", "variation"):
            from secrets import randbits
            seed = randbits(32)
            if body["action"] == "variation":
                from world.heraldry_workshop import design
                spec = design(seed, {}, heraldry.clean_spec(body.get("spec")))
            else:
                spec = heraldry.design(seed, {}, expanded=True)
        else:
            spec = heraldry.clean_spec(body.get("spec"))
        if body.get("format") == "png":
            from studio_routes.parsers import BinaryResponse
            from world.heraldry_png import png
            return BinaryResponse(png(spec, 800), "image/png")
    except ValueError as exc:
        return JsonResponse({"valid": False, "reason": str(exc)})
    return JsonResponse({"valid": True, "spec": spec, "blazon": heraldry.blazon(spec),
                         "blazons": heraldry.blazons(spec), "svg": heraldry.svg(spec)})


def post_arms_import(_world_id: str, world_dir: str, body: Body,
                     _context: Context) -> JsonResponse:
    """Keep an author's imported picture for a realm's, house's or place's
    arms, and answer the record the lore save keeps."""
    from world import arms_images
    try:
        return JsonResponse(arms_images.store(
            world_dir, "arms", str(body.get("group") or "realms"), str(body.get("target") or ""),
            body.get("data"), raster=body.get("raster"), name=body.get("name")))
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_flags_import(_world_id: str, world_dir: str, body: Body,
                      _context: Context) -> JsonResponse:
    """Keep an author's imported picture for a realm's flag."""
    from world import arms_images
    try:
        return JsonResponse(arms_images.store(
            world_dir, "flags", None, str(body.get("target") or ""),
            body.get("data"), raster=body.get("raster"), name=body.get("name")))
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


from studio_routes.map_views import post_map_views
from studio_routes.map_sketches import post_map_sketches
from studio_routes.story_canvas import post_story_canvases
from studio_routes.world_tour import post_world_tour
from studio_routes.place_finder import post_place_shortlists
from studio_routes.sync_safety import post_sync_safety
from studio_routes.cave_scenes import post_cave_scene
from studio_routes.large_maps import post_large_map_oblique, post_large_map_preview, post_large_map_sheet
from world.ui_text import Text, error_body, sidecars


@document_snapshot_read
def _lore_catalogue(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.lore_scope import catalog, with_suggested_scopes
    return JsonResponse(with_suggested_scopes(world_dir, catalog(world_dir, text=True)))


def post_lore_import(_world_id: str, world_dir: str, body: Body,
                     _context: Context) -> JsonResponse:
    from world import lore_import
    from world.manager import invalidate_search_index
    try:
        action = body.get('action')
        if action == 'preview':
            result = lore_import.prepare(world_dir, body.get('files'), body.get('conversion'),
                                         body.get('columns'), body.get('source_app'))[0]
        elif action == 'list':
            result = lore_import.list_batches(world_dir)
        elif action == 'aliases':
            # What a wiki link in the Compendium may mean among imported pages.
            result = lore_import.alias_index(world_dir)
        elif action == 'catalog':
            # The author's lore by category and what it applies to (world/lore_scope.py).
            return _lore_catalogue(_world_id, world_dir, {}, {})
        elif action in ('templates', 'template-change'):
            from world import lore_templates
            result = (lore_templates.library(world_dir) if action == 'templates' else
                      lore_templates.change(world_dir, body.get('revision'),
                          operation=body.get('operation', 'save'), identifier=body.get('template'),
                          name=body.get('name'), category=body.get('category'), text=body.get('text'),
                          fields=body.get('fields')))
        elif action in ('set-preview', 'set-make', 'several-preview', 'several-make'):
            # A lore set or a list of names made into pages (world/lore_starters.py),
            # previewed first; a make from a stale preview is a Conflict (409).
            from world import lore_starters
            if action == 'set-preview':
                result = lore_starters.plan_set(world_dir, body.get('set'))
            elif action == 'set-make':
                result = lore_starters.make_set(world_dir, body.get('set'), body.get('token'), body.get('selected'))
            elif action == 'several-preview':
                result = lore_starters.plan_several(world_dir, body.get('names'), body.get('kind'))
            else:
                result = lore_starters.make_several(world_dir, body.get('names'), body.get('kind'),
                                                    body.get('token'), body.get('selected'))
        elif action == 'link-preview':
            from world.lore_autolink import preview
            result = preview(world_dir, body.get('text'), exclude=body.get('exclude', ''),
                             title=body.get('title', ''))
        elif action == 'commit':
            result = lore_import.commit(world_dir, body.get('files'), body.get('token'), body.get('selected'),
                                        body.get('conversion'), body.get('columns'), body.get('source_app'))
        elif action == 'relationship-preview':
            from world.lore_relationships import preview
            result = preview(world_dir, body.get('id'), body.get('revision'), body.get('source'), body.get('target'), body.get('type'), body.get('target_batch'), extra=body.get('details'))
        elif action == 'relationship-links-preview':
            from world.lore_relationships import preview_links
            result = preview_links(world_dir, body.get('id'), body.get('revision'), body.get('source'))
        elif action == 'relationship':
            from world.lore_relationships import change
            result = change(world_dir, body.get('id'), body.get('revision'), operation=body.get('operation','add'), source=body.get('source'), target=body.get('target'), kind=body.get('type'), token=body.get('token'), relationship_id=body.get('relationship_id'), target_batch=body.get('target_batch'), target_revision=body.get('target_revision'), extra=body.get('details'))
        elif action == 'location':
            result = lore_import.change_location(world_dir, body.get('id'), body.get('revision'),
                page_id=body.get('page_id'), point=body.get('point'), operation=body.get('operation', 'set'),
                index=body.get('index'))
        elif action in ('attach', 'detach'):
            # A file attached to a record after its import, or taken off it.
            result = lore_import.attach(world_dir, body.get('id'), body.get('revision'),
                page_id=body.get('page_id'), name=body.get('name'), data=body.get('data'), operation=action)
        elif action in ('note-attach', 'note-detach'):
            # A file attached to a page written in CartoVox (world/lore_attachments.py).
            from world.lore_attachments import change as attach_to_note
            result = attach_to_note(world_dir, body.get('slug'), body.get('revision'),
                                    operation='attach' if action == 'note-attach' else 'detach',
                                    name=body.get('name'), data=body.get('data'))
        elif action == 'set-tags':
            # An imported page's tags, kept in its own front matter (world/lore_scope.py).
            from world.lore_scope import set_page_tags
            result = set_page_tags(world_dir, body.get('id'), body.get('revision'), body.get('page_id'),
                                   body.get('tags'))
        elif action == 'dismiss-changes':
            # The last rebuild's "changed since the rebuild" note put away on
            # one page, until the next rebuild (world/rebuild_follow.py).
            from world.rebuild_follow import dismiss_lore_changes
            result = dismiss_lore_changes(world_dir, body.get('page_id'))
        elif action == 'edit-page':
            result = lore_import.edit_page(world_dir, body.get('id'), body.get('revision'),
                page_id=body.get('page_id'), markdown=body.get('markdown'),
                operation=body.get('operation', 'set'))
        elif action in ('edit-record', 'merge-record', 'unmerge-record', 'duplicates'):
            # A record's type, aliases and fields edited, and two records for
            # one thing merged into one (world/lore_records.py).
            from world import lore_records
            if action == 'edit-record':
                result = lore_records.edit_record(world_dir, body.get('id'), body.get('revision'),
                    page_id=body.get('page_id'), entity_type=body.get('type'), aliases=body.get('aliases'),
                    fields=body.get('fields'), players=body.get('players'), operation=body.get('operation', 'set'),
                    # Absent keeps what it applies to; null is "a point on the map".
                    **({'scope': body.get('scope')} if 'scope' in body else {}),
                    # Absent keeps its place in the page tree; null is the top.
                    **({'parent': body.get('parent')} if 'parent' in body else {}))
            elif action == 'merge-record':
                result = lore_records.merge_record(world_dir, body.get('id'), body.get('revision'),
                    page_id=body.get('page_id'), target_batch=body.get('target_batch'),
                    target_page=body.get('target_page'))
            elif action == 'unmerge-record':
                result = lore_records.unmerge_record(world_dir, body.get('id'), body.get('revision'),
                                                     page_id=body.get('page_id'))
            else:
                result = {'records': lore_records.duplicates(world_dir, body.get('id'), body.get('page_id'))}
        elif action in ('merge-suggest', 'merge', 'unmerge', 'merge-all-preview', 'merge-all', 'unmerge-all'):
            # An imported page merged with the world's own entry (world/lore_merges.py),
            # or every page that names exactly one entry, reviewed first.
            from world import lore_merges
            if action == 'merge-suggest':
                result = lore_merges.suggestions(world_dir, body.get('id'), body.get('page_id'))
            elif action == 'merge-all-preview':
                result = lore_merges.bulk_preview(world_dir, body.get('id'))
            elif action == 'merge-all':
                group = lore_merges.bulk_merge(world_dir, body.get('id'), body.get('token'), body.get('pages'))
                result = dict(lore_import.read(world_dir, body.get('id'), False), bulk=group)
            elif action == 'unmerge-all':
                count = lore_merges.unmerge_bulk(world_dir, body.get('id'), body.get('bulk'))
                result = dict(lore_import.read(world_dir, body.get('id'), False), unmerged=count)
            else:
                lore_merges.merge(world_dir, body.get('id'), body.get('page_id'),
                                  body.get('entity') if action == 'merge' else None)
                result = lore_import.read(world_dir, body.get('id'), False)
        elif action in ('trash', 'restore'):
            result = lore_import.move(world_dir, body.get('id'), body.get('revision'), action == 'restore')
        elif action in ('read', 'originals'):
            if type(body.get('trash', False)) is not bool:
                raise ValueError('Invalid trash flag')
            result = getattr(lore_import, action)(world_dir, body.get('id'), body.get('trash', False))
        else:
            raise ValueError('Unknown lore import action')
        if action in ('commit', 'trash', 'restore', 'location', 'edit-page', 'set-tags', 'merge', 'unmerge', 'attach', 'detach',
                      'note-attach', 'note-detach',
                      'merge-all', 'unmerge-all', 'set-make', 'several-make',
                      'edit-record', 'merge-record', 'unmerge-record'):
            invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(result)
    except lore_import.Conflict as error:
        return JsonResponse(error_body(error), 409)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def _live_vault_action(world_dir: str, action: str, body: Body) -> dict:
    """A linked folder kept in two-way sync with the Compendium (world/live_vault.py).

    ``live-link`` takes a typed path for the browser build; the desktop app
    links through its native folder picker instead."""
    from world import live_vault
    page = body.get('page')
    if action == 'live-status': return live_vault.status(world_dir)
    if action == 'live-pending': return live_vault.pending(world_dir)
    if action == 'live-link': return live_vault.link(world_dir, body.get('folder'))
    if action == 'live-unlink': return live_vault.unlink(world_dir)
    if action == 'live-sync': return live_vault.sync(world_dir)
    if action == 'live-compare': return live_vault.compare(world_dir, page)
    if action == 'live-resolve': return live_vault.resolve(world_dir, page, body.get('choice'))
    if action == 'live-delete': return live_vault.confirm_delete(world_dir, page, body.get('delete') is True)
    if action == 'live-restore': return live_vault.restore_page(world_dir, page)
    if action == 'pages-list':
        from world.your_pages import list_pages
        return {**list_pages(world_dir), 'live': live_vault.status(world_dir).get('linked', False)}
    if action == 'pages-read':
        from world.your_pages import read_page
        return read_page(world_dir, page)
    raise ValueError('Unknown live vault action')


def post_vault_sync(_world_id: str, world_dir: str, body: Body,
                    _context: Context) -> JsonResponse:
    """An edited Obsidian vault brought back: review, apply, undo (world/vault_sync.py)."""
    from world import vault_sync
    from world.lore_override import UnreadableProjectFile
    from world.manager import invalidate_search_index
    try:
        action = body.get('action')
        if isinstance(action, str) and action.startswith(('live-', 'pages-')):
            return JsonResponse(_live_vault_action(world_dir, action, body))
        if action in ('inbox-status', 'inbox-create', 'inbox-preview', 'inbox-apply'):
            from world import notes_inbox
            if action == 'inbox-status': result = notes_inbox.status()
            elif action == 'inbox-create': result = notes_inbox.create()
            elif action == 'inbox-preview': result = notes_inbox.preview(world_dir)
            else: result = notes_inbox.apply(world_dir, dict(body))
        elif action == 'preview':
            result = vault_sync.prepare(world_dir, body)
        elif action == 'apply':
            result = vault_sync.apply(world_dir, body)
        elif action == 'undo':
            result = vault_sync.undo(world_dir)
        elif action == 'forget':
            result = vault_sync.forget(world_dir, body.get('page'))
        elif action == 'unhide':
            result = vault_sync.unhide(world_dir, body.get('page'))
        elif action == 'status':
            result = vault_sync.status(world_dir)
        else:
            raise ValueError('Unknown vault sync action')
        if action in ('apply', 'undo', 'forget', 'unhide', 'inbox-apply'):
            invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(result)
    except vault_sync.Conflict as error:
        return JsonResponse({'error': str(error)}, 409)
    except UnreadableProjectFile as error:
        return JsonResponse({'error': str(error)}, 409)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': error_text(error)}, 400)


def post_writing_import(_world_id: str, world_dir: str, body: Body,
                        _context: Context) -> JsonResponse:
    from world.manager import invalidate_search_index
    from world.writing_interchange import (
        _safe_stem, decode_data_url, prepare_writing_file, section_words,
        scrivener_folder_upload, store_prepared_writing,
    )

    try:
        if body.get("files") is not None:
            # A Scrivener project picked as a folder arrives file by file.
            raw, filename = scrivener_folder_upload(body.get("files"))
        else:
            raw = decode_data_url(body.get("data_url") or "")
            filename = body.get("filename") or ""
        prepared = prepare_writing_file(raw, filename, body.get("source") or "")
        from world.manuscript.transfer import bind_transfer_places
        bind_transfer_places(world_dir, prepared)
        if body.get("preview"):
            # Say what would happen, and write nothing.
            #
            # Importing was a blind operation: an author chose a file and
            # found out what CartoVox had made of it only afterwards. That is how
            # a book whose chapter breaks were missed became a single
            # eighty-five-thousand-word chapter nobody had agreed to, and how
            # a second book could be poured into the first without anyone
            # being asked. Both are visible here before a file is touched.
            from world.manuscript import clean_title
            from world.manuscript.storage import display_title

            sections = prepared["sections"]
            return JsonResponse({"preview": {
                "filename": prepared["original_name"],
                "stem": prepared["stem"],
                **({"book_title": prepared["book_title"]} if prepared.get("book_title") else {}),
                "chapter_count": len(sections),
                "word_count": sum(section_words(section["markdown"])
                                  for section in sections),
                **({'warnings':prepared['warnings']} if prepared.get('warnings') else {}),
                "chapters": [
                    {"title": display_title(section["title"], clean_title(section["title"], what="Chapter")),
                     "words": section_words(section["markdown"])}
                    for section in sections[:40]],
            }})
        manuscript_book = str(body.get("book") or "").strip()
        create_manuscript_book = bool(body.get("create_book")) and not manuscript_book
        chapter_specs: list[dict[str, str]] = []
        imported_titles: list[str] = []
        if manuscript_book or create_manuscript_book:
            from world.manuscript import (
                MAX_CHAPTER_BYTES, MAX_TITLE_CHARS, clean_title, list_manuscript,
            )

            books = list_manuscript(world_dir)["books"]
            if create_manuscript_book:
                # The book's own title (its Title property or title
                # heading) before the file's name the client sends.
                book_heading = (prepared.get("book_title") or body.get("book_title")
                                or prepared["stem"])
                base_book = clean_title(book_heading, what="Book")
                manuscript_book = base_book
                used_books = {book["id"].casefold() for book in books}
                suffix = 2
                while manuscript_book.casefold() in used_books:
                    marker = f" {suffix}"
                    manuscript_book = (
                        base_book[:MAX_TITLE_CHARS - len(marker)].rstrip() + marker)
                    suffix += 1
                selected = {"chapters": []}
            else:
                selected = next(
                    (book for book in books if book["id"] == manuscript_book), None)
                if selected is None:
                    raise ValueError("Book not found")
            used = {row["file"].casefold() for row in selected["chapters"]}
            sections = prepared["sections"]
            for index, section in enumerate(sections):
                requested = (body.get("chapter_title")
                             if len(sections) == 1 and index == 0 else None)
                # The client names a chapter for its file. A heading read off
                # the top of the writing ("Chapter Three: The Market") is
                # taken out of the text, so it is the title or it is lost.
                if requested and _safe_stem(f"{requested}.txt") == prepared["stem"] != section["title"]:
                    requested = None
                heading = requested or section["title"]
                base = clean_title(heading, what="Chapter")
                title = base
                suffix = 2
                while title.casefold() in used:
                    marker = f" {suffix}"
                    title = base[:MAX_TITLE_CHARS - len(marker)].rstrip() + marker
                    suffix += 1
                used.add(title.casefold())
                imported_titles.append(title)
                markdown = str(section.get("markdown") or "")
                if len(markdown.encode("utf-8")) > MAX_CHAPTER_BYTES:
                    raise ValueError(
                        f"{title} is larger than "
                        f"{MAX_CHAPTER_BYTES // (1024 * 1024)} MB")
                # A Scrivener binder also carries each chapter's synopsis,
                # notes, scene titles and the Part it opens; other files
                # carry none of these.
                # The file takes the safe name; the chapter keeps its title
                # as written, with its colons and question marks.
                chapter_specs.append({
                    "file": title, "title": heading if title == base else title, "markdown": markdown,
                    **{key: section[key] for key in ("synopsis", "notes", "scenes", "part")
                       if section.get(key)}})
        result = store_prepared_writing(
            world_dir, prepared, create_author_page=not bool(manuscript_book))
        payload: dict[str, Any] = {"imported": result}
        if manuscript_book and chapter_specs:
            from world.manuscript import create_book, create_chapters, list_manuscript

            if create_manuscript_book:
                create_book(world_dir, manuscript_book,
                            display=book_heading if manuscript_book == base_book else manuscript_book)
            book = create_chapters(
                world_dir, manuscript_book, chapter_specs, after=body.get("after"))
            if prepared.get("research"):
                # A Scrivener project's Research folder goes on the book's shelf.
                from world.manuscript.research import shelve_research
                payload["research"] = shelve_research(world_dir, manuscript_book, prepared["research"])
            chapters = [
                next(row for row in book["chapters"]
                     if row["file"].casefold() == title.casefold())
                for title in imported_titles
            ]
            payload.update({
                "book": manuscript_book,
                "chapters": chapters,
                "manuscript": list_manuscript(world_dir),
            })
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(payload, 201)
    except (OSError, TypeError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def post_travel_route(_world_id: str, world_dir: str, body: Body,
                      _context: Context) -> JsonResponse:
    from world.travel import solve_travel_route
    from world.travel_ground import TravelRouteUnavailable

    if body.get("scope") == "region":
        return _region_travel(lambda: _region_solve(world_dir, body),
                              suggestion=body.get("suggested") is True)
    try:
        result = solve_travel_route(
            world_dir,
            str(body.get("start_id") or ""),
            str(body.get("end_id") or ""),
            mode=str(body.get("mode") or "foot"),
            season=str(body.get("season") or "annual"),
            profile=str(body.get("profile") or "balanced"),
            party_size=body.get("party_size") or 4,
            departure_day=body.get("departure_day"),
            **({"drawn": body["drawn"]} if body.get("drawn") is not None else {}),
            **({"rim_kmh": body["rim_kmh"]} if body.get("rim_kmh") not in (None, "") else {}),
            **({"year": body.get("year"), "history_branch": body.get("history_branch") or "canon"}
               if body.get("year") not in (None, "") else
               {"history_branch": body['history_branch']} if body.get('history_branch') and body['history_branch'] != 'canon' else {}),
        )
        # Read in the campaign's own dates when a campaign is open.
        if body.get("campaign_id"):
            from world.campaign import date_journey
            result = date_journey(world_dir, body["campaign_id"], result)
        return JsonResponse(result)
    except TravelRouteUnavailable as exc:
        if body.get("suggested") is True:
            return JsonResponse({"suggestion_unavailable": True})
        return JsonResponse(error_body(exc), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_travel_itinerary(_world_id: str, world_dir: str, body: Body,
                          _context: Context) -> JsonResponse:
    """A journey of several legs (world/travel.py solve_itinerary), each with
    its own way of travel and rest days, with its Markdown."""
    from world.travel import itinerary_markdown, solve_itinerary

    try:
        result = solve_itinerary(
            world_dir, body.get("stops"), body.get("legs"),
            season=str(body.get("season") or "annual"),
            profile=str(body.get("profile") or "balanced"),
            party_size=body.get("party_size") or 4,
            year=body.get("year"), history_branch=str(body.get("history_branch") or "canon"),
            departure_day=body.get("departure_day"), rim_kmh=body.get("rim_kmh"))
        result["markdown"] = itinerary_markdown(result)
        if body.get("campaign_id"):
            from world.campaign import date_journey
            result = date_journey(world_dir, body["campaign_id"], result)
        return JsonResponse(result)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_travel_roll(_world_id: str, world_dir: str, body: Body,
                     _context: Context) -> JsonResponse:
    """Roll the road (world/travel_reading.py roll_road): an encounter check
    on each day of a solved journey's journal, with its Markdown."""
    from world.travel_reading import road_markdown, roll_road
    from world.ui_text import sidecars

    try:
        rolled = roll_road(world_dir, body.get("journal"), seed=body.get("seed"),
                           journey=str(body.get("journey") or ""), rerolls=body.get("rerolls"),
                           weather=body.get("weather"))
        rolled["markdown"] = road_markdown(rolled, str(body.get("start_name") or "")[:120],
                                           str(body.get("end_name") or "")[:120])
        return JsonResponse(sidecars(rolled))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _region_solve(world_dir: str, body: Body) -> dict:
    from world.region_travel import solve
    if body.get("drawn") is not None:
        from world.region_travel_drawn import solve_drawn
        return solve_drawn(world_dir, body["drawn"], mode=str(body.get("mode") or "foot"),
                           season=str(body.get("season") or "annual"),
                           party_size=body.get("party_size") or 4,
                           face="back" if body.get("face") == "back" else "front")
    return solve(world_dir, str(body.get("start_id") or ""), str(body.get("end_id") or ""),
                 mode=str(body.get("mode") or "foot"), season=str(body.get("season") or "annual"),
                 party_size=body.get("party_size") or 4,
                 profile=str(body.get("profile") or "balanced"))


def _region_travel(read, *, suggestion: bool = False) -> JsonResponse:
    """A region world's Travel (world/region_travel.py): its answer, or the
    error it gives in plain words."""
    from world.region_travel import RegionRouteUnavailable

    try:
        return JsonResponse(read())
    except RegionRouteUnavailable as exc:
        if suggestion:
            return JsonResponse({"suggestion_unavailable": True})
        return JsonResponse(error_body(exc, str(exc.args[0])), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        # Raised with a Text, the error is said in the reader's language.
        return JsonResponse(error_body(exc, str(exc.args[0] if exc.args else exc)), 400)


def post_weather_route(_world_id: str, world_dir: str, body: Body,
                       _context: Context) -> JsonResponse:
    """Weather along a solved route for a chosen departure day; on a region
    world's region (``scope: region``) with the region's own temperatures."""
    from world.weather_route import route_weather

    if body.get("scope") == "region":
        from world.region_travel import route_weather as region_weather
        route = body.get("route") or {}
        return _region_travel(lambda: region_weather(
            world_dir, face=body["face"] if body.get("face") in ("back", "edge") else "front",
            coordinates=route.get("coordinates") if isinstance(route, dict) else route,
            stages=route.get("stages") if isinstance(route, dict) else None,
            travel_days=body.get("travel_days"), mode=str(body.get("mode") or "foot"),
            departure_day=body.get("departure_day"), seed=body.get("seed"),
            steps=body.get("steps") or 12, sweep=body.get("sweep") or 24,
            start_name=str(body.get("start_name") or ""), end_name=str(body.get("end_name") or "")))
    try:
        route = body.get("route") or {}
        coordinates = route.get("coordinates") if isinstance(route, dict) else route
        return JsonResponse(route_weather(
            world_dir, coordinates, body.get("travel_days"),
            mode=str(body.get("mode") or "ship"),
            departure_day=body.get("departure_day"),
            seed=body.get("seed"), steps=body.get("steps") or 12,
            frequency=body.get("frequency"), intensity=body.get("intensity"),
            variability=body.get("variability"),
            sweep=body.get("sweep") or 24,
            start_name=str(body.get("start_name") or ""),
            end_name=str(body.get("end_name") or "")))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_campaign_region_table(world_id: str, world_dir: str, body: Body,
                               _context: Context) -> JsonResponse:
    """A region world's region as the campaign's table on the tabletop
    (world/region_table.py): the scene to open, made when needed."""
    from world.region_table import open_table

    def read() -> dict:
        settings = {key: body.get(key) for key in ("view", "grid", "cell_miles", "unit")}
        return open_table(world_dir, world_id, str(body.get("campaign_id") or ""), settings)
    return _region_travel(read)


def post_campaign_battle(_world_id: str, world_dir: str, body: Body,
                         _context: Context) -> JsonResponse:
    """Fight a battle as set up, without keeping it: the simulator's answer.

    With ``read: "place"`` it only reads the place and the day's weather, so
    the setup can suggest a ford or walls before anything is fought.
    """
    from world.campaign import _find, load_campaigns, world_calendar
    from world.campaign_battles import fight, read
    from world.ui_text import error_body

    # The simulator's errors carry their message, so the setup says them in
    # the reader's language (world/ui_text.py).
    try:
        data = load_campaigns(world_dir)
        campaign = _find(data, str(body.get("campaign_id") or data.get("active_id") or ""))
        if body.get("read") == "place":
            return JsonResponse(read(world_dir, campaign, body.get("place"), body.get("day")))
        return JsonResponse(fight(world_dir, campaign, body.get("setup"), body.get("seed"),
                                  calendar=world_calendar(world_dir)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc, str(exc)), 404)
    except KeyError as exc:
        return JsonResponse(error_body(exc, error_text(exc)), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc, str(exc)), 400)


def post_campaign_war(_world_id: str, world_dir: str, body: Body,
                      _context: Context) -> JsonResponse:
    """A campaign's war read for playing (world/campaign_war.py plan): its
    units' routed legs, warnings, battles, ticker and dates. The war is the
    one sent (a draft being edited) or a saved one by ``war_id``."""
    from world.campaign import _find, load_campaigns
    from world.campaign_war import plan
    from world.ui_text import error_body

    try:
        data = load_campaigns(world_dir)
        campaign = _find(data, str(body.get("campaign_id") or data.get("active_id") or ""))
        war = body.get("war")
        if not isinstance(war, dict):
            war = next((row for row in campaign.get("wars") or [] if row["id"] == str(body.get("war_id") or "")), None)
            if war is None:
                raise KeyError(Text("War not found"))
        return JsonResponse(plan(world_dir, campaign, war))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc, str(exc)), 404)
    except KeyError as exc:
        return JsonResponse(error_body(exc, error_text(exc)), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc, str(exc)), 400)


def post_nation_brief_check(_world_id: str, world_dir: str, body: Body,
                            _context: Context) -> JsonResponse:
    from world.names import installed_tongues
    from world.nation_brief import check as check_roster
    from world.tongues import specs_from_world_dir

    try:
        with installed_tongues(specs_from_world_dir(world_dir)):
            return JsonResponse(check_roster(world_dir, body.get("brief") or body))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_nation_brief(_world_id: str, world_dir: str, body: Body,
                      _context: Context) -> JsonResponse:
    from world.names import installed_tongues
    from world.nation_brief import load_roster, roster_revision, save_roster
    from world.tongues import specs_from_world_dir

    # The roster is saved whole, so a save made from an older read of it
    # would drop a nation added in another window: it names the revision it
    # read, and a stale one is answered 409 with the roster as it stands.
    revision = body.get("revision")
    held = roster_revision(world_dir)
    if not isinstance(revision, str) or not revision:
        return JsonResponse(error_body(Text("This save did not say which saved roster it changes. Reload the"
                                            " nations and try again.")), 400)
    if revision != held:
        return JsonResponse({
            **error_body(Text("The realm roster changed in another window since this one read it.")),
            "conflict": {"brief": load_roster(world_dir), "revision": held}}, 409)
    if not isinstance(body.get("brief"), dict):
        return JsonResponse(error_body(Text("Send the whole roster as brief")), 400)
    try:
        with installed_tongues(specs_from_world_dir(world_dir)):
            saved = save_roster(world_dir, body["brief"])
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse({"brief": saved, "saved": True,
                         "revision": roster_revision(world_dir),
                         "note": "Re-simulate this world to place "
                                 "the realms it describes."})


def post_climate_compare(_world_id: str, world_dir: str, body: Body,
                         _context: Context) -> JsonResponse:
    from world.climate_lab import compare_climate
    from world.ui_text import sidecars

    try:
        return JsonResponse(sidecars(compare_climate(
            world_dir, body.get("changes") or {})))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_planet_whatif(world_id: str, world_dir: str, body: Body,
                       _context: Context) -> JsonResponse:
    """Another tilt, day, star or orbit solved coarsely on this world's own
    ground beside the world as it is (world/planet_whatif.py). Writes
    nothing; applying is ``/climate-apply`` with the answer's ``fields``."""
    from world.planet_whatif import Superseded, Unavailable, preview

    allowed = {"changes", "year_follows_orbit", "active_revision"}
    if any(key not in allowed for key in body):
        return JsonResponse(error_body(Text("Send the planet's settings as 'changes'.")), 400)
    changes = body.get("changes")
    if not isinstance(changes, dict) or not changes:
        return JsonResponse(error_body(Text("Planet changes must be an object")), 400)
    try:
        return JsonResponse(preview(
            world_dir, world_id, changes,
            year_follows_orbit=bool(body.get("year_follows_orbit")),
            expected_revision=body.get("active_revision")))
    except Superseded as exc:
        return JsonResponse({**error_body(exc), "superseded": True}, 409)
    except Unavailable as exc:
        return JsonResponse({**error_body(exc), "unavailable": True}, 409)
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    except (EOFError, OSError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 503)


def post_climate_review(_world_id: str, world_dir: str, body: Body,
                        _context: Context) -> JsonResponse:
    from world.climate_lab import review_bundle

    try:
        bundle = review_bundle(
            world_dir, body.get("locations") or [], body.get("note") or "")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    # Written beside the world so the author chooses what to share.
    # Nothing leaves this machine.
    atomic_write_json(os.path.join(world_dir, "climate_review.json"), bundle)
    return JsonResponse({"written": "climate_review.json", "review": bundle})


def post_map_document(_world_id: str, world_dir: str, body: Body,
                      _context: Context) -> JsonResponse:
    from world import map_documents
    try:
        if body.get("action") == "original":
            # An imported image's original, kept beside the saved maps; the
            # reply is the asset's working copy and its reference.
            return JsonResponse(map_documents.store_original(world_dir, body.get("data")))
        if body.get("action") in ("read-originals", "keep-originals"):
            # Originals travelling in portable files (art packs, recipes).
            return JsonResponse(map_documents.portable_originals(world_dir, body))
        return JsonResponse({"document": map_documents.save_document(world_dir, dict(body))})
    except map_documents.DocumentConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def render_studio_options(body: Body) -> dict[str, Any]:
    return {
        "resolution": body.get("resolution") or "4k",
        "base": body.get("base") or "full",
        "layers": body.get("layers"),
        "textures": body.get("textures") or {},
        "detail": float(body.get("detail") or 0.0),
        "appearance": body.get("appearance"),
        "layer_order": body.get("layer_order"),
        # The interface language the sheet's own words are lettered in.
        "language": body.get("language"),
    }


def render_studio_plan(world_dir: str, body: Body
                       ) -> tuple[dict[str, Any] | None, JsonResponse | None]:
    """Return ``(plan, error_response)`` for the shared render-plan step."""

    from world import render_studio as render_studio_mod

    try:
        return render_studio_mod.plan(
            world_dir, **render_studio_options(body)), None
    except FileNotFoundError as exc:
        return None, JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return None, JsonResponse(error_body(exc), 400)


def post_render_studio_plan(_world_id: str, world_dir: str, body: Body,
                            _context: Context) -> JsonResponse:
    from world.manifest import shared_reads

    # Its readers parsed the world summary and the map's lore files some
    # thirty times; inside shared_reads each is parsed once.
    with shared_reads():
        render_plan, error = render_studio_plan(world_dir, body)
    if error is not None:
        return error
    from world.job_costs import render_cost

    return JsonResponse({**{key: value for key, value in render_plan.items()
                            if not key.startswith("_")},
                         "cost": render_cost(render_plan)})


def _preview_width(body: Body, plan: Mapping[str, Any]) -> int:
    from world.render_studio import resolution_width

    requested = body.get("width", 1024)
    if type(requested) is not int or requested < 1:
        raise ValueError(Text("Enter a positive whole number for the preview width."))
    output = resolution_width(body.get("resolution") or "4k")
    size = plan["resolution"]
    # Size the entire composition even for a one-layer update. Allow for the
    # raw, packed and prepared RGBA layers and two floating-point composites.
    bytes_per_pixel = 64 + 12 * len(plan["layers"])
    pixel_budget = (512 * 1024 ** 2) // bytes_per_pixel
    limit = math.isqrt(pixel_budget * output ** 2 // (size["width"] * size["height"]))
    if limit < 256:
        raise ValueError(Text("This sheet is too tall for a preview. Choose a wider canvas."))
    return resolution_width(min(max(256, requested), output, limit, 4096))


def post_render_studio_preview(_world_id: str, world_dir: str, body: Body,
                               _context: Context) -> RouteResponse:
    from world import render_studio as render_studio_mod
    from world.manifest import shared_reads

    # The sheet is planned twice, to refuse a bad request and to draw it;
    # inside shared_reads its files and the map's lore are read once.
    with shared_reads():
        plan, error = render_studio_plan(world_dir, body)
        if error is not None:
            return error
        # Each concurrent composition/background request owns its preview bytes.
        # No shared file can be overwritten before the HTTP response is sent.
        try:
            with tempfile.TemporaryDirectory(prefix="atlas-render-preview-") as scratch:
                target = os.path.join(scratch, "preview.png")
                render_studio_mod.preview(world_dir, target, width=_preview_width(body, plan),
                                          **render_studio_options(body))
                with open(target, "rb") as handle:
                    image = handle.read()
        except (OSError, ValueError) as exc:
            return JsonResponse(error_body(exc), 400)
    return BinaryResponse(image, content_type="image/png", cache_control="no-store")


def post_render_studio_preview_layers(_world_id: str, world_dir: str, body: Body,
                                      _context: Context) -> RouteResponse:
    """The preview's layers as drawn, for the browser to colour and flatten
    (world/render_studio.preview_layers, web/render-live-preview.js).

    One binary reply: four bytes giving the header's length, the JSON header,
    then each layer's RGBA pixels, zlib-compressed when the browser asked
    for ``"encoding": "deflate"``.
    """
    import json
    import struct
    import zlib
    from world import render_studio as render_studio_mod
    from world.manifest import shared_reads

    # The sheet is planned twice, to refuse a bad request and to draw it;
    # inside shared_reads its files and the map's lore are read once.
    with shared_reads():
        plan, error = render_studio_plan(world_dir, body)
        if error is not None:
            return error
        only = body.get("only")
        if only is not None and (not isinstance(only, list) or len(only) > 64
                                 or any(not isinstance(item, str) for item in only)):
            return JsonResponse(error_body(Text("Name the preview layers to draw as a list.")), 400)
        deflate = body.get("encoding") == "deflate"
        try:
            header, sheets = render_studio_mod.preview_layers(
                world_dir, width=_preview_width(body, plan), only=only, **render_studio_options(body))
        except (OSError, ValueError) as exc:
            return JsonResponse(error_body(exc), 400)
    parts = []
    offset = 0
    for entry, sheet in zip(header["layers"], sheets):
        data = sheet.tobytes()
        if deflate:
            # The fastest level: these travel to the same machine, and the
            # ink layers are mostly empty and shrink to almost nothing anyway.
            data = zlib.compress(data, 1)
        entry.update(offset=offset, length=len(data))
        offset += len(data)
        parts.append(data)
    header["encoding"] = "deflate" if deflate else "raw"
    head = json.dumps(header, separators=(",", ":")).encode("utf-8")
    return BinaryResponse(struct.pack("<I", len(head)) + head + b"".join(parts),
                          content_type="application/octet-stream", cache_control="no-store")


def post_render_studio_decorate_seas(_world_id: str, world_dir: str, body: Body,
                                     _context: Context) -> JsonResponse:
    """Painting strokes that lay sea ornaments on the sheet's open water
    (world/sea_ornaments.decorate_sheet); nothing is written."""
    from world import sea_ornaments

    plan, error = render_studio_plan(world_dir, body)
    if error is not None:
        return error
    seed, layer, keep = body.get("seed"), body.get("layer"), body.get("keep") or []
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2 ** 31 - 1:
        return JsonResponse(error_body(Text("A painting seed is a whole number from 0 to 2147483647.")), 400)
    if not isinstance(layer, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", layer):
        return JsonResponse(error_body(Text("Choose a drawing layer for the sea ornaments.")), 400)
    if (not isinstance(keep, list) or len(keep) > 200
            or any(not isinstance(point, list) or len(point) != 2
                   or any(isinstance(value, bool) or not isinstance(value, (int, float))
                          or not math.isfinite(value) for value in point) for point in keep)):
        return JsonResponse(error_body(Text("Kept ornaments must be a list of sheet positions.")), 400)
    try:
        strokes = sea_ornaments.decorate_sheet(world_dir, plan, seed=seed, layer=layer,
                                               keep=[(float(x), float(y)) for x, y in keep])
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse({"strokes": strokes})


def post_render_flyover(_world_id: str, world_dir: str, body: Body, _context: Context) -> RouteResponse:
    from world import render_flyover
    fmt = str(body.get("format", "webp"))
    try:
        result = render_flyover.export(world_dir, str(body.get("name") or ""), body.get("points"), fmt)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return BinaryResponse(result, render_flyover.FORMATS[fmt], cache_control="no-store")


def post_render_studio_oblique(_world_id: str, world_dir: str, body: Body,
                               _context: Context) -> JsonResponse:
    """Tilt a finished render and report what the camera did.

    A POST because it writes a picture into the bundle. The picture itself
    comes back through the GET beside it, so a reader that only wants to look
    again does not rebuild it.
    """
    from world import oblique, render_studio

    def _number(key: str, fallback: float | None) -> float | None:
        raw = body.get(key)
        if raw is None or raw == "":
            return fallback
        try:
            return float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number") from None

    try:
        bundle = render_studio.resolve_render(world_dir, str(body.get("name") or ""))
        report = render_studio.oblique_view(
            world_dir, bundle,
            pitch_deg=_number("pitch", oblique.DEFAULT_PITCH_DEGREES),
            exaggeration=_number("exaggeration", None),
            relief_share=_number("relief", oblique.DEFAULT_RELIEF_SHARE),
            face_shade=_number("shade", oblique.DEFAULT_FACE_SHADE),
            upright_labels=body.get("upright_labels") is True,
            sky=str(body.get("sky") or "clear"))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    report.pop("file", None)
    return JsonResponse(report)


def post_render_studio_editable_terrain(
        _world_id: str, world_dir: str, body: Body,
        _context: Context) -> JsonResponse:
    """Suggest native vector artwork from saved terrain without changing it."""

    from world import editable_terrain

    options = render_studio_options(body)
    try:
        if body.get("refresh"):
            # The vectors made from terrain before the world was rebuilt,
            # brought up to the rebuilt ground where the author left them be.
            return JsonResponse(editable_terrain.refresh(
                world_dir,
                base=options["base"],
                appearance=options["appearance"],
                layer_order=options["layer_order"],
            ))
        return JsonResponse(editable_terrain.generate(
            world_dir,
            mode=body.get("mode"),
            amount=body.get("amount"),
            base=options["base"],
            appearance=options["appearance"],
            layer_order=options["layer_order"],
        ))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _coordinate(body: Body, key: str) -> float | None:
    raw = body.get(key)
    if raw in (None, ""):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def tester_report_build(world_dir: str, body: Body
                        ) -> tuple[dict[str, Any] | None, JsonResponse | None]:
    """Return ``(report, error_response)`` shared by preview and write."""

    from world import tester_report as tester_report_mod

    share = body.get("share")
    share = share if isinstance(share, dict) else {}
    try:
        return tester_report_mod.build(
            world_dir,
            expected=body.get("expected") or "",
            observed=body.get("observed") or "",
            steps=body.get("steps") or "",
            latitude=_coordinate(body, "latitude"),
            longitude=_coordinate(body, "longitude"),
            layer=body.get("layer") or "",
            checklist_id=body.get("checklist") or "",
            answers=body.get("answers") or {},
            share={key: bool(value) for key, value in share.items()}), None
    except FileNotFoundError as exc:
        return None, JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return None, JsonResponse(error_body(exc), 400)


def post_tester_report_preview(_world_id: str, world_dir: str, body: Body,
                               _context: Context) -> JsonResponse:
    from world import tester_report as tester_report_mod

    report, error = tester_report_build(world_dir, body)
    if error is not None:
        return error
    # Read it before you write it: the whole privacy claim rests on the
    # tester being able to see exactly what was collected.
    return JsonResponse({"report": report,
                         "markdown": tester_report_mod.to_markdown(report)})


def post_tester_report_write(_world_id: str, world_dir: str, body: Body,
                             _context: Context) -> JsonResponse:
    from world import tester_report as tester_report_mod

    report, error = tester_report_build(world_dir, body)
    if error is not None:
        return error
    try:
        written = tester_report_mod.write(
            world_dir, report, screenshot=body.get("screenshot") or None)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse({
        "name": written["name"], "files": written["files"],
        "markdown": written["markdown"],
        "folder": f"{tester_report_mod.REPORTS_DIRNAME}/{written['name']}"})


def post_checkpoint(world_id: str, world_dir: str, body: Body,
                    _context: Context) -> JsonResponse:
    from world.manager import get_world, rebuild_index
    from world.manifest import record_revision
    from world.ring_system import is_ring_system, load_system, resolve_ring, ring_dir as resolve_ring_dir

    world = get_world(world_id)
    if not world or not world.get("manifest"):
        return JsonResponse(error_body(Text("World not found")), 404)
    label = str(body.get("label") or "Author checkpoint").strip()[:120]
    extra: dict[str, Any] | None = None
    if is_ring_system(world_dir):
        system = load_system(world_dir)
        if system is not None:
            chosen = resolve_ring(system, str(body.get("ring") or "").strip() or None)
            sheet_id = str(chosen["id"])
            sheet_dir = resolve_ring_dir(world_dir, sheet_id)
            sheet_rev = record_revision(
                sheet_dir, kind="checkpoint", label=label,
                resolved_config=read_json(os.path.join(sheet_dir, "world_config.json"), {}),
            )
            extra = {"sheet_id": sheet_id, "sheet_revision": sheet_rev["id"]}
    revision = record_revision(
        world_dir, kind="checkpoint", label=label,
        resolved_config=read_json(
            os.path.join(world_dir, "world_config.json"), {}),
        extra=extra,
    )
    rebuild_index()
    return JsonResponse({"revision": revision, "world": get_world(world_id)})


def post_erosion_preview(_world_id: str, world_dir: str, body: Body,
                         _context: Context) -> JsonResponse:
    from world.erosion_lab import preview as erosion_preview
    from world.ui_text import sidecars

    try:
        divisor = int(body.get("divisor") or 4)
        return JsonResponse(sidecars(erosion_preview(
            world_dir, body.get("settings") or {}, divisor=divisor)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_coast_lab_try(_world_id: str, world_dir: str, body: Body,
                       _context: Context) -> JsonResponse:
    """The Coast Lab's try: the same wear on the ground before the sea shaped
    it, at other settings. Approximate, and nothing is written."""
    from world.coast_lab import try_summary

    settings = body.get("settings") or {}
    if not isinstance(settings, dict):
        return JsonResponse({"error": "Coast settings must be an object"}, 400)
    try:
        return JsonResponse(try_summary(world_dir, settings, body.get("divisor")))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_cataclysm_chronicle(_world_id: str, world_dir: str, body: Body,
                             _context: Context) -> JsonResponse:
    """Keep a played cataclysm in the Chronicle as a dated disaster, through
    the Chronicle's own edit and Undo (world/cataclysm.py keep_in_chronicle)."""
    from world.cataclysm import keep_in_chronicle
    from world.historical_maps import ChronicleConflict
    try:
        return JsonResponse(keep_in_chronicle(world_dir, body))
    except ChronicleConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _feature_operation(build: Callable[..., Any]) -> JsonResponse:
    try:
        return JsonResponse(build())
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc, error_text(exc)), 400)


def post_feature_civilization_operation(_world_id: str, world_dir: str,
                                        body: Body,
                                        _context: Context) -> JsonResponse:
    from world.feature_civilization import (
        build_settlement_feature_operation, settlement_fit_overlay)

    if body.get("action") == "fit":
        return _feature_operation(lambda: settlement_fit_overlay(world_dir))
    return _feature_operation(lambda: build_settlement_feature_operation(
        world_dir,
        body.get("feature_id"),
        body.get("action"),
        target_latitude=body.get("target_latitude"),
        target_longitude=body.get("target_longitude"),
        settlement_tier=body.get("settlement_tier", "town"),
        settlement_name=body.get("settlement_name"),
        expected_revision=body.get("active_revision"),
    ))


def post_feature_class_operation(_world_id: str, world_dir: str, body: Body,
                                 _context: Context) -> JsonResponse:
    from world.feature_classification import build_biome_feature_operation

    return _feature_operation(lambda: build_biome_feature_operation(
        world_dir,
        body.get("feature_id"),
        body.get("action"),
        expected_revision=body.get("active_revision"),
    ))


def post_feature_realm_operation(_world_id: str, world_dir: str, body: Body,
                                 _context: Context) -> JsonResponse:
    from world.feature_realm import build_realm_feature_operation

    return _feature_operation(lambda: build_realm_feature_operation(
        world_dir,
        body.get("feature_id"),
        body.get("action"),
        expected_revision=body.get("active_revision"),
    ))


def post_nation_operation(_world_id: str, world_dir: str, body: Body,
                          _context: Context) -> JsonResponse:
    """Check a Nations panel edit -- painted ground, a removal or a merge --
    against the saved world and return the records to stage. Nothing is
    written: the edits are applied by one rebuild of the peoples."""
    from world.nations import stage_operation

    return _feature_operation(lambda: stage_operation(world_dir, body or {}))


def post_own_regions(_world_id: str, world_dir: str, body: Body,
                     _context: Context) -> JsonResponse:
    """One change from the Regions panel -- a region drawn, painted, merged,
    split, renamed or deleted, or a natural region edited -- saved at once
    (world/own_regions.change). Nothing is simulated. A stale ``revision``
    answers 409 with the regions as they now stand."""
    from world.own_regions import RegionConflict, change, listing_for
    try:
        return JsonResponse(sidecars(change(world_dir, body or {})))
    except RegionConflict as exc:
        conflict = listing_for(world_dir, (body or {}).get("map") or None)
        return JsonResponse({**error_body(exc), "conflict": sidecars(conflict)}, 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except KeyError as exc:
        return JsonResponse(error_body(exc.args[0] if exc.args and isinstance(exc.args[0], Text)
                                       else exc), 404)
    except (OSError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def post_nations_preview(_world_id: str, world_dir: str, body: Body,
                         _context: Context) -> RouteResponse:
    """The ground the Nations panel's strength, naval reach and natural
    borders would give, grown on the saved world without a rebuild
    (world/nation_preview.py), packed as the panel's realm field."""
    from world.nation_preview import payload
    from world.nations import FIELD_CONTENT_TYPE

    try:
        return BinaryResponse(payload(world_dir, body or {}), FIELD_CONTENT_TYPE,
                              cache_control="no-store")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse({"error": error_text(exc)}, 422)


def post_feature_fantasy_operation(_world_id: str, world_dir: str,
                                   body: Body,
                                   _context: Context) -> JsonResponse:
    from world.feature_fantasy import build_fantasy_feature_operation

    return _feature_operation(lambda: build_fantasy_feature_operation(
        world_dir,
        body.get("feature_id"),
        body.get("action"),
        expected_revision=body.get("active_revision"),
    ))


def post_feature_route_operation(_world_id: str, world_dir: str, body: Body,
                                 _context: Context) -> JsonResponse:
    from world.feature_routes import build_route_feature_operation

    return _feature_operation(lambda: build_route_feature_operation(
        world_dir,
        body.get("feature_id"),
        body.get("action"),
        latitude=body.get("latitude"),
        longitude=body.get("longitude"),
        expected_revision=body.get("active_revision"),
    ))


def post_feature_keep_operation(_world_id: str, world_dir: str, body: Body,
                                _context: Context) -> JsonResponse:
    from world.feature_keeps import build_keep_operation

    return _feature_operation(lambda: build_keep_operation(
        world_dir,
        body.get("feature_id"),
        expected_revision=body.get("active_revision"),
    ))


def post_river_line_check(_world_id: str, world_dir: str, body: Body,
                          _context: Context) -> JsonResponse:
    """The basins a drawn river line crosses on the saved world, read before
    it is staged; nothing is written (world/river_lines.py)."""
    from world.river_lines import check_line

    return _feature_operation(lambda: check_line(
        world_dir,
        body.get("points"),
        keep_valley=body.get("keep_valley") is True,
        branch=body.get("branch") is True, parent=body.get("parent"),
        expected_revision=body.get("active_revision"),
    ))


def post_river_suggestions(_world_id: str, world_dir: str, body: Body,
                           _context: Context) -> JsonResponse:
    from world.river_suggestions import suggest

    return _feature_operation(lambda: suggest(
        world_dir, body.get("source"), body.get("meander", 0),
        body.get("parent"), body.get("active_revision")))


def post_river_branch_check(_world_id: str, world_dir: str, body: Body,
                            _context: Context) -> JsonResponse:
    """The branch of a river a click would take away, read off the saved
    world; nothing is written (world/river_branches.py)."""
    from world.river_branches import check_removal

    return _feature_operation(lambda: check_removal(
        world_dir, body.get("lon"), body.get("lat")))


def post_river_pick(_world_id: str, world_dir: str, body: Body,
                    _context: Context) -> JsonResponse:
    """Select an existing saved river as an editable spline (world/river_lines.py)."""
    from world.river_lines import pick_river

    rank = body.get("rank")
    return _feature_operation(lambda: pick_river(
        world_dir, body.get("lon"), body.get("lat"),
        river_rank=int(rank) if rank is not None else None,
        expected_revision=body.get("active_revision")))


def post_river_source_trace(_world_id: str, world_dir: str, body: Body,
                            _context: Context) -> JsonResponse:
    """Trace a river source over the saved world's elevation (world/river_sources.py, RV3)."""
    from world.river_sources import trace_on_world

    return _feature_operation(lambda: trace_on_world(world_dir, body))


def post_lake_suggestions(_world_id: str, world_dir: str, body: Body,
                          _context: Context) -> JsonResponse:
    from world.lake_suggestions import survey

    return _feature_operation(lambda: survey(
        world_dir, body.get("active_revision"), body.get("basin"), body.get("level_m")))


def post_feature_terrain_operation(_world_id: str, world_dir: str,
                                   body: Body,
                                   _context: Context) -> JsonResponse:
    from world.feature_terrain import build_feature_terrain_operation

    return _feature_operation(lambda: build_feature_terrain_operation(
        world_dir,
        body.get("feature_id"),
        body.get("action"),
        amount_m=body.get("amount_m", 1200),
        strength=body.get("strength", 0.8),
        expected_revision=body.get("active_revision"),
    ))


def post_home_fate(world_id: str, world_dir: str, body: Body,
                   context: Context) -> JsonResponse:
    """Read a world's fate, move a recovering epoch, quote a copy, or ruin one.

    ``read`` and ``epoch`` answer in the request. ``quote`` and
    ``estimate_only`` price the copy and write nothing. ``apply`` starts a
    costed job that writes a new world or a variant. The original is replaced
    only when ``destination`` is ``overwrite`` and ``overwrite`` is true.
    """
    from studio_routes.job_costs import precheck
    from world.home_fate import KINDS, forecast, load, public, run_job, set_epoch
    from world.jobs import JobLaunch

    from world.ring_system import ring_dir

    body = body or {}
    action = str(body.get("action") or "read")
    try:
        sheet_dir = ring_dir(world_dir, body.get("ring"))
        ring = os.path.basename(sheet_dir) if sheet_dir != world_dir else None
        if action == "read":
            result = public(load(sheet_dir))
            if result["present"]:
                from world.manifest import read_json
                cfg = read_json(os.path.join(sheet_dir, "world_config.json"), {}) or {}
                if cfg.get("world_shape", "globe") == "globe" and not os.path.isfile(os.path.join(sheet_dir, "flat_world.json")):
                    result["ring_preset"] = {
                        "ring_globe": world_id, "ring_globe_land_mode": "exact",
                        "flat_width_km": 36000 if result["kind"] == "recovering" else 16000,
                        "flat_height_km": 1600, "ring_light_source": "orbital",
                        "stellar_irradiance_wm2": 1512,
                    }
            return JsonResponse({**result, "ring": ring})
        if action == "epoch":
            return JsonResponse(set_epoch(sheet_dir, str(body.get("epoch") or "")))
        if action not in ("quote", "apply"):
            raise ValueError(Text("Ask to read, set the epoch, quote, or ruin this world."))
        quoted = forecast(sheet_dir, copy_from=world_dir if body.get("destination") != "overwrite" else None)
        if action == "quote" or body.get("estimate_only") is True:
            held = precheck({**dict(body), "estimate_only": True}, quoted)
            return held if held is not None else JsonResponse({"cost": quoted})
        kind = str(body.get("kind") or "")
        if kind not in KINDS:
            raise ValueError(Text("Ask for a ruined or a recovering home."))
        destination = str(body.get("destination") or "new")
        if destination not in ("new", "variant", "overwrite"):
            raise ValueError(Text("Choose a separate world, a variant, or replace the original."))
        if destination == "overwrite" and body.get("overwrite") is not True:
            raise ValueError(Text("Overwrite only when you ask to replace the original."))
        held = precheck(body, quoted)
        if held is not None:
            return held
        worlds_root_fn = context.get("worlds_root") if context else None
        worlds_root = (str(worlds_root_fn()) if worlds_root_fn
                       else os.path.dirname(os.path.abspath(world_dir)))
        launch = context.get("launch") if context else None
        if launch is None:
            raise RuntimeError("Job route lacks context launch")
        name = body.get("name") if isinstance(body.get("name"), str) else None
        payload, status = launch(JobLaunch(
            world_id=world_id,
            seed=None,
            preset=kind,
            first_line=Text("Saving…"),
            first_step=Text("Saving…"),
            runner=lambda handle: run_job(
                handle, world_dir, worlds_root, kind=kind,
                destination=destination, name=name, ring=ring, code=body.get("lang")),
            kind="home_fate",
            cancellable=destination != "overwrite",
            world_dir=world_dir if destination == "overwrite" else None,
            memory_estimate_bytes=int(quoted["peak_bytes"]),
            started_response={"cost": quoted, "destination": destination, "kind": kind},
        ))
        return JsonResponse(payload, status)
    except KeyError as exc:
        return JsonResponse(error_body(exc.args[0]), 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)


def post_detail_sections(_world_id: str, world_dir: str, body: Body,
                         _context: Context) -> JsonResponse:
    """List, add, remove, note or bake a detail section.

    ``estimate_only`` quotes a bake through the costed-jobs precheck and
    writes nothing. A world with no sections is not given a sidecar by a
    list or a note.
    """
    from studio_routes.job_costs import precheck
    from world import detail_sections

    action = str((body or {}).get("action") or "list")
    try:
        if action == "bake":
            held = precheck(body, detail_sections.forecast(world_dir, body or {}))
            if held is not None:
                return held
        return JsonResponse(detail_sections.handle(world_dir, body or {}))
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)


def post_biome_names(_world_id: str, world_dir: str, body: Body,
                     _context: Context) -> JsonResponse:
    """Read the biomes an author can paint, or give one the world's own name.

    ``{"action": "read"}`` lists them. ``{"action": "rename", "biome": key,
    "name": text}`` sets the name; an empty name restores the simulated one.
    """
    from world.biome_author import catalog, change_name
    action = str(body.get("action") or "read")
    try:
        if action == "rename":
            change_name(world_dir, body.get("biome"), body.get("name"))
        elif action != "read":
            raise ValueError(Text("Ask to read or rename."))
        return JsonResponse({"biomes": catalog(world_dir)})
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def post_sculpt_levels(_world_id: str, world_dir: str, body: Body,
                       _context: Context) -> JsonResponse:
    from world.sculpt_height import palette
    try:
        return JsonResponse({"levels_m": palette(world_dir, body.get("action", "read"),
                                                  body.get("level_m"))})
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)


def post_refined_sculpt_height(_world_id: str, world_dir: str, body: Body,
                               _context: Context) -> JsonResponse:
    from world.regional_projects import load_regional_projects
    from world.regional_refinement import refined_height_at
    projects = load_regional_projects(world_dir, decorate=False)["projects"]
    project = next((row for row in projects if row["id"] == body.get("project_id")), None)
    if project is not None:
        try:
            height = refined_height_at(world_dir, project, float(body.get("lon")), float(body.get("lat")))
            if height is not None:
                return JsonResponse({"height_m": height})
        except (OSError, TypeError, ValueError):
            pass
    return JsonResponse(error_body(Text("The ground under the brush could not be read.")), 404)


def post_sculpt_review(world_id: str, world_dir: str, body: Body,
                       _context: Context) -> JsonResponse:
    from world.sculpt_review import review_world
    try:
        return JsonResponse(review_world(
            world_dir, world_id, body.get("overrides"),
            body.get("override_strategy", "append"), body.get("active_revision")))
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)


def _ground_bounds(ground: object) -> tuple:
    """A ground window's bounds, ``{"row0", "row1", "col0", "col1"}`` in the
    map's cells, as continent_sculpt.window_bounds reads them."""
    if not isinstance(ground, dict):
        raise ValueError("Ask for the ground as row0, row1, col0 and col1")
    return tuple(ground.get(key) for key in ("row0", "row1", "col0", "col1"))


def post_continent_sculpt(world_id: str, world_dir: str, body: Body,
                          _context: Context) -> JsonResponse:
    """A stroke painted on a continent map, made into the world's edit.

    ``{"number": N, "edit": <a painted stroke>}`` answers the record to stage
    and apply as any other sculpt (its ``fold`` is the stroke's mean over
    each world cell, measured on the continent's fine ground), the fine
    change for the pending preview and what it comes to on both maps
    (world/continent_sculpt.py).

    Move island (world/continent_island_moves.py): ``{"number", "pick":
    {"lat", "lon", "together"}}`` picks up the island there (the world's own
    landmass or one only the continent holds), with ``together`` "group" its
    whole authored chain; an ``edit`` with ``mode:
    "island_move"`` (the pick, its ``target`` and ``rotation_deg``) answers a
    continent island's record. ``{"number", "ground": {"row0", "row1", "col0",
    "col1"}}`` answers the saved fine ground there, which the browser paints
    a stroke on under the pointer before it is measured. Writes nothing."""
    from world.continents import ContinentsUnavailable
    from world.continent_sculpt import fold, ground_window
    from world import continent_island_moves
    try:
        number = int(body.get("number"))
    except (TypeError, ValueError):
        return JsonResponse(error_body(Text("A continent is named by its number")), 400)
    edit = body.get("edit")
    pending = body.get("pending") or []
    picked = body.get("pick")
    ground = body.get("ground")
    if picked is None and ground is None and (
            not isinstance(edit, dict) or not isinstance(pending, list)):
        return JsonResponse(error_body(Text("Send the stroke as 'edit' and those before it as 'pending'")),
                            400)
    try:
        if ground is not None:
            return JsonResponse(ground_window(world_dir, number, _ground_bounds(ground)))
        if picked is not None:
            if not isinstance(picked, dict):
                raise ValueError("Say where to pick up the island: pick.lat and pick.lon")
            return JsonResponse(continent_island_moves.pick(
                world_dir, number, float(picked.get("lat")), float(picked.get("lon")),
                scope=picked.get("together")))
        pending = [row for row in pending if isinstance(row, dict)]
        if edit.get("mode") == "island_move":
            return JsonResponse(continent_island_moves.move(world_dir, number, edit, pending))
        return JsonResponse(fold(world_dir, number, edit, pending))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except LookupError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 409)
    except (ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)


def post_region_sculpt(world_id: str, world_dir: str, body: Body,
                       _context: Context) -> JsonResponse:
    """A stroke painted on a region map, made into the world's edit.

    ``{"region": id, "level": L, "edit": <a painted stroke>, "pending": [...],
    "step": k}`` answers the record to stage and apply as any other sculpt
    (its ``fold`` is the stroke's mean over each world cell, measured on the
    region's finest simulated step, or step ``k`` when finer), the change
    for the pending preview and what it comes to on both maps
    (world/region_sculpt.py).

    Move island (world/region_island_moves.py): ``{"region", "level",
    "pick": {"lat", "lon", "together"}}`` picks up the island there (the
    world's own landmass or one only the region holds), with ``together``
    "group" its whole authored chain; an ``edit`` with ``mode:
    "island_move"`` (the pick, its ``target`` and ``rotation_deg``) answers a
    region island's record. ``{"region", "level", "ground": {...}, "step"}``
    answers the painting step's stored ground over those finest-step cells,
    for the browser's repaint under the pointer. Writes nothing."""
    from world.continents import ContinentsUnavailable
    from world.region_maps import RegionError
    from world.region_sculpt import fold, ground_window
    from world import region_island_moves
    region = str(body.get("region") or "")
    level = str(body.get("level") or "standard")
    edit = body.get("edit")
    pending = body.get("pending") or []
    picked = body.get("pick")
    ground = body.get("ground")
    if picked is None and ground is None and (
            not isinstance(edit, dict) or not isinstance(pending, list)):
        return JsonResponse(error_body(Text("Send the stroke as 'edit' and those before it as 'pending'")),
                            400)
    step = body.get("step")
    try:
        if ground is not None:
            return JsonResponse(ground_window(world_dir, region, level, _ground_bounds(ground),
                                              step=None if step is None else int(step)))
        if picked is not None:
            if not isinstance(picked, dict):
                raise ValueError("Say where to pick up the island: pick.lat and pick.lon")
            return JsonResponse(region_island_moves.pick(
                world_dir, region, level, float(picked.get("lat")), float(picked.get("lon")),
                scope=picked.get("together")))
        pending = [row for row in pending if isinstance(row, dict)]
        if edit.get("mode") == "island_move":
            return JsonResponse(region_island_moves.move(world_dir, region, level, edit, pending))
        return JsonResponse(fold(world_dir, region, level, edit, pending,
                                 step=None if step is None else int(step)))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except LookupError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc),
                             "needs_update": True}, 409)
    except (RegionError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)


def post_sculpt_quick_look(world_id: str, world_dir: str, body: Body,
                           _context: Context) -> JsonResponse:
    """Climate, rivers and biomes solved coarsely over the pending edits."""
    allowed = {"active_revision", "elevation_nudges", "region_briefs"}
    if any(key not in allowed for key in body):
        return JsonResponse({
            "error": ("Pending terrain edits must be sent as "
                      "'elevation_nudges' or 'region_briefs'."),
            "received": sorted(str(key) for key in body),
        }, 400)
    try:
        from world.quick_look import quick_look
        return JsonResponse(quick_look(
            world_dir, world_id, body.get("elevation_nudges", []),
            region_briefs=body.get("region_briefs"),
            expected_revision=body.get("active_revision")))
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": error_text(exc)}, 400)
    except (EOFError, OSError, zipfile.BadZipFile) as exc:
        return JsonResponse({
            **error_body(Text("The saved terrain could not be read for a quick look.")),
            "detail": str(exc),
        }, 422)


def post_sculpt_measure(world_id: str, world_dir: str, body: Body,
                        _context: Context) -> JsonResponse:
    """The change one pending Erode stroke makes, for the live Sculptor
    (world.sculpt_preview.measure_stroke). Writes nothing."""
    allowed = {"active_revision", "elevation_nudges", "id"}
    if any(key not in allowed for key in body):
        return JsonResponse(error_body(Text("A measure takes the pending edits and the id of one")), 400)
    try:
        from world.sculpt_preview import measure_stroke
        return JsonResponse(measure_stroke(
            world_dir, body.get("elevation_nudges", []), body.get("id"),
            expected_revision=body.get("active_revision")))
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": error_text(exc)}, 400)
    except (EOFError, OSError, zipfile.BadZipFile) as exc:
        return JsonResponse({**error_body(Text("The saved terrain could not be read to measure the stroke.")),
                             "detail": str(exc)}, 422)


def post_sculpt_preview(world_id: str, world_dir: str, body: Body,
                        _context: Context) -> JsonResponse:
    # A body that carries the edits under some other name previewed nothing
    # and answered 200, so a mistyped field looked exactly like a world the
    # brushes did not touch. An empty body still means "no pending edits",
    # which is how the editor clears the overlay.
    allowed = {"active_revision", "elevation_nudges", "region_briefs", "projection"}
    if any(key not in allowed for key in body):
        return JsonResponse({
            "error": ("Pending terrain edits must be sent as "
                      "'elevation_nudges' or 'region_briefs'."),
            "received": sorted(str(key) for key in body),
        }, 400)
    try:
        from world.sculpt_preview import preview_world
        payload = preview_world(
            world_dir,
            world_id,
            body.get("elevation_nudges", []),
            expected_revision=body.get("active_revision"),
            projection=body.get("projection", "equirectangular"),
            region_briefs=(body.get("region_briefs")
                           if "region_briefs" in body else None),
        )
        return JsonResponse(payload)
    except RuntimeError as exc:
        # The client asked about a revision that is no longer active.
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": error_text(exc)}, 400)
    except (EOFError, OSError, zipfile.BadZipFile) as exc:
        return JsonResponse({
            **error_body(Text("The saved terrain could not be read for preview.")),
            "detail": str(exc),
        }, 422)


def post_geology(world_id: str, world_dir: str, body: Body,
                 context: Context) -> JsonResponse:
    from world.lithology import change, RevisionConflict
    from world.jobs import REGISTRY
    # Hold the same lock used to launch generation while validating/writing.
    # A queued or running rebuild may replace authoritative project files.
    with REGISTRY.lock:
        job = REGISTRY.jobs.get(world_id) or {}
        if job.get("status") in {"running", "queued", "starting"}:
            return JsonResponse(error_body(Text("Wait for this world's build to finish before editing rocks.")), 409)
        try:
            return JsonResponse(change(world_dir, body))
        except RevisionConflict as exc:
            return JsonResponse(error_body(exc), 409)
        except (ValueError, TypeError, KeyError) as exc:
            return JsonResponse(error_body(exc), 400)
        except (OSError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse({**error_body(Text("Saved geology could not be read or written.")), "detail": str(exc)}, 422)


def _worked_goods(world_dir: str) -> list:
    """What the markets read of the deposits (world/goods.py ``_minerals``):
    each worked deposit's town, kind, good and the words its goods are
    described by, and the author's own goods. An edit that leaves this as it
    was leaves the lore alone."""
    from world.deposit_edits import own_goods
    from world.deposits import world_deposits
    rows = [("own goods", json.dumps(own_goods(world_dir), sort_keys=True))]
    for record in world_deposits(world_dir, write_cache=False).get("deposits") or []:
        town = (record.get("nearest_settlement") or {}).get("id")
        if record.get("worked") and town:
            rows.append((town, record["mineral"], record.get("good"), record.get("name"),
                         record.get("grade"), record.get("size"), record.get("reason"),
                         record.get("mineral_name"), bool(record.get("secret"))))
    return sorted(rows, key=repr)


def post_deposits(world_id: str, world_dir: str, body: Body,
                  _context: Context) -> JsonResponse:
    """Add, change, move, remove or restore a deposit, or keep a kind of the
    author's own (world/deposit_edits.py). The ``revision`` the edits were
    read at is named; a stale one answers 409 with the current revision.

    The deposits are read again at once. When the edit changes what the
    markets are made of (a worked deposit near a town), the lore is applied
    again, as a lore save does, so the town's market, its Compendium page and
    the exports carry it; and every saved edit takes a canon revision.
    """
    from world.document_lock import DocumentBusy, document_lock

    try:
        with document_lock(world_dir):
            return _save_deposits(world_id, world_dir, body)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)


def _save_deposits(world_id: str, world_dir: str, body: Body) -> JsonResponse:
    from world import deposit_edits, deposits
    from world.jobs import REGISTRY
    from world.manifest import UnreadableProjectFile, record_revision
    from studio_routes.world_read_common import unreadable_project_file
    with REGISTRY.lock:
        job = REGISTRY.jobs.get(world_id) or {}
        if job.get("status") in {"running", "queued", "starting"}:
            return JsonResponse(error_body(Text("Wait for this world's build to finish before editing deposits.")), 409)
        try:
            before = _worked_goods(world_dir)
            result = deposit_edits.change(world_dir, body)
        except deposit_edits.DepositEditConflict as exc:
            try:
                revision = deposit_edits.read(world_dir)["revision"]
            except UnreadableProjectFile:
                revision = None
            return JsonResponse({**error_body(exc), "revision": revision}, 409)
        except UnreadableProjectFile as exc:
            return unreadable_project_file(exc)
        except KeyError as exc:
            return JsonResponse(error_body(exc.args[0] if exc.args else exc), 404)
        except FileNotFoundError:
            return JsonResponse(error_body(Text("This world has no saved data to read deposits from.")), 404)
        except (ValueError, TypeError) as exc:
            return JsonResponse(error_body(exc), 400)
        except (OSError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse({**error_body(Text("Saved deposits could not be read or written.")),
                                 "detail": str(exc)}, 422)
    incomplete: list[str] = []
    lore_changed = False
    try:
        if _worked_goods(world_dir) != before:
            from world.lore_override import reapply_to_world
            from world.manager import invalidate_search_index
            from world.markets import world_goods
            # The goods as just saved, not as the request began.
            with world_goods(world_dir):
                reapply_to_world(world_dir, incomplete=incomplete)
            invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
            lore_changed = True
        record_revision(world_dir, kind="canon_edit", label="Deposit edit",
                        resolved_config=read_json(os.path.join(world_dir, "world_config.json"), {}))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        incomplete.append(str(Text("The deposit was saved, but the markets could not be read again: {error}",
                                   error=str(exc))))
    payload = deposits.route_payload(world_dir)
    return JsonResponse({key: value for key, value in {
        "revision": result["document"]["revision"], "id": result["id"], "undo": result["undo"],
        "record": result.get("record"), "kind": result.get("kind"), "good": result.get("good"),
        "lore_changed": lore_changed, "incomplete": incomplete or None, "deposits": payload,
    }.items() if value is not None})


def post_region_maps(_world_id: str, world_dir: str, body: Body,
                     _context: Context) -> JsonResponse:
    """Frame an extent of the world as a region map and keep it
    (world/region_maps.py), or only frame it (``dry_run``): the record with
    every detail level's steps and estimate. The same extent again finds the
    same region."""
    from world.continents import ContinentsUnavailable
    from world.region_maps import RegionError, create_region
    try:
        return JsonResponse(create_region(world_dir, body.get("extent"), body.get("name"),
                                          dry_run=bool(body.get("dry_run"))))
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except RegionError as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 500)


def _drawn_region_candidates(world_dir: str, body: Body, size: Mapping[str, Any],
                             brief: Any, band: Any) -> JsonResponse:
    """Versions of a region built from the author's own map (Import or
    Draw, world/region_drawing.py): the confirmed map is read as the build
    reads it, kept beside the host planet, and every version keeps it."""
    import binascii
    from studio_routes.jobs import _terrain_upload
    from world import region_drawing as rd
    from world.manager import worlds_dir
    count = body.get("count", 9)
    if isinstance(count, bool) or count not in (6, 9):
        return JsonResponse(error_body(Text("Choose 6 or 9 versions")), 400)
    upload = body.get("terrain_import")
    if isinstance(upload, Mapping) and isinstance(upload.get("interpretation"), Mapping):
        # The map is the region itself: never placed on a larger world.
        upload = {**upload, "interpretation": {**upload["interpretation"],
                                               "complete_world": False}}
    try:
        terrain = _terrain_upload(upload, str(worlds_dir()))
        sheet = rd.from_terrain(terrain)
    except (ValueError, TypeError, binascii.Error, OSError) as exc:
        return JsonResponse(error_body(exc), 400)
    rd.save(rd.base_path(world_dir, sheet["digest"]), sheet)
    return JsonResponse(rd.search(world_dir, size, sheet, brief, band, count=count))


def post_region_world_candidates(_world_id: str, world_dir: str, body: Body,
                                 _context: Context) -> JsonResponse:
    """The best places on a region world's host planet for a region of its
    size and brief (world/region_worlds.py), each with a preview cut from
    the planet. The request's size, choices, brief and latitude band win
    over the ones the host was built for."""
    from world import region_worlds as rw
    from world.manifest import load_manifest
    record = (load_manifest(world_dir) or {}).get(rw.MANIFEST_KEY) or {}
    if isinstance(record.get("disc"), Mapping):
        # A disc world has one place on its globe: the disc itself.
        from world import disc_worlds as dw
        try:
            found = dw.candidate(world_dir, record["disc"])
        except (OSError, KeyError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse({"error": f"The disc's globe could not be read: {exc}"}, 409)
        return JsonResponse({"label": dw.size_label(record["disc"]), "shape": "disc",
                             "reading": rw.read_aim(body.get("brief", record.get("brief")), None,
                                                    body.get("choices", record.get("choices"))),
                             "candidates": [found]})
    asked = dict(record.get("size") or {}, **{k: body[k] for k in ("size", "width", "height", "unit")
                                              if k in body})
    try:
        size = rw.clean_size(asked)
        count = int(body.get("count") or rw.DEFAULT_CANDIDATES)
        count = min(rw.MAX_CANDIDATES, max(rw.MIN_CANDIDATES, count))
        brief = body.get("brief", record.get("brief"))
        band = body.get("latitude_band", record.get("latitude_band"))
        if body.get("terrain_import") is not None:
            return _drawn_region_candidates(world_dir, body, size, brief, band)
        choices = body.get("choices", record.get("choices"))
        return JsonResponse(rw.search(world_dir, size, brief, band, count=count, choices=choices))
    except rw.RegionWorldError as exc:
        return JsonResponse(error_body(exc), 400)
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    except (OSError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse({"error": f"The host planet could not be read: {exc}"}, 409)


from studio_routes.city_world import post_city_ground, post_city_names  # noqa: E402

def post_river_service_preview(_world_id: str, world_dir: str, body: Body,
                               _context: Context) -> JsonResponse:
    """Preview an ordered navigable river-service path between two landings."""
    from world.river_service import preview_river_service

    try:
        payload = preview_river_service(
            world_dir,
            body.get("origin"),
            body.get("destination"),
            direction=str(body.get("direction") or "both"),
        )
        return JsonResponse(payload)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_continent_slope_curve(
    world_id: str,
    world_dir: str,
    body: Body,
    _context: Context,
) -> JsonResponse:
    """Fast synchronous actions for the Ringworld Slope Detail Curve card:
    ``estimate``, ``auto_fit``, and instant bidirectional ``swap_previous``."""
    from world import continent_slope_detail as csd
    from world.continents import ContinentsUnavailable

    payload = body or {}
    action = str(payload.get("action") or "estimate").strip().lower()
    raw_num = payload.get("number")
    if raw_num is None:
        return JsonResponse(error_body(Text("A continent number is required.")), 400)
    try:
        number = int(raw_num)
        if number < 1:
            raise ValueError("A continent number must be positive.")
        if action in ("estimate", "auto_fit"):
            return JsonResponse(csd.estimate_curve(world_dir, number, payload))
        if action == "swap_previous":
            return JsonResponse(csd.swap_previous_detail(world_dir, number))
        return JsonResponse(error_body(Text("Unknown slope curve action.")), 400)
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_world_slope_curve(
    world_id: str,
    world_dir: str,
    body: Body,
    _context: Context,
) -> JsonResponse:
    """Fast synchronous actions for the Ringworld World Map Slope Detail Curve:
    ``estimate``, ``auto_fit``, and instant bidirectional ``swap_previous``."""
    from world import world_slope_detail as wsd

    payload = body or {}
    action = str(payload.get("action") or "estimate").strip().lower()
    try:
        if action in ("estimate", "auto_fit"):
            return JsonResponse(wsd.estimate_world_curve(world_dir, payload))
        if action == "swap_previous":
            return JsonResponse(wsd.swap_previous_world_detail(world_dir))
        return JsonResponse(error_body(Text("Unknown slope curve action.")), 400)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


WORLD_ACTION_ROUTES = (
    # A city's names in its place's tongue, and its ground read again (world/city_world.py).
    _world_route("/api/worlds/{world_id}/city-names", "city-names", post_city_names),
    _world_route("/api/worlds/{world_id}/city-ground", "city-ground", post_city_ground),
    _world_route("/api/worlds/{world_id}/map-views", "map-views", post_map_views),
    _world_route("/api/worlds/{world_id}/map-sketches", "map-sketches", post_map_sketches),
    _world_route("/api/worlds/{world_id}/story-canvases", "story-canvases", post_story_canvases),
    _world_route("/api/worlds/{world_id}/world-tour", "world-tour", post_world_tour),
    _world_route('/api/worlds/{world_id}/place-shortlists', 'place-shortlists', post_place_shortlists),
    _world_route('/api/worlds/{world_id}/cave-scene', 'cave-scene', post_cave_scene),
    _world_route('/api/worlds/{world_id}/sync-safety', 'sync-safety', post_sync_safety),
    _world_route("/api/worlds/{world_id}/geology", "geology", post_geology),
    _world_route("/api/worlds/{world_id}/deposits", "deposits", post_deposits),
    _world_route("/api/worlds/{world_id}/region-maps", "region-maps", post_region_maps),
    _world_route("/api/worlds/{world_id}/region-world/candidates", "region-world/candidates",
                 post_region_world_candidates),
    _world_route("/api/worlds/{world_id}/lexicon/rename/preview", "lexicon/rename/preview",
                 post_lexicon_rename_preview),
    _world_route("/api/worlds/{world_id}/lexicon/rename/apply", "lexicon/rename/apply",
                 post_lexicon_rename_apply),
    _world_route("/api/worlds/{world_id}/lore-import", "lore-import", post_lore_import),
    _world_route("/api/worlds/{world_id}/arms/preview", "arms/preview", post_arms_preview),
    _world_route("/api/worlds/{world_id}/arms/import", "arms/import", post_arms_import),
    _world_route("/api/worlds/{world_id}/publication", "publication", post_publication),
    _world_route("/api/worlds/{world_id}/flags/preview", "flags/preview", post_flags_preview),
    _world_route("/api/worlds/{world_id}/flags/import", "flags/import", post_flags_import),
    _world_route("/api/worlds/{world_id}/map-documents", "map-documents",
                 post_map_document),
    _world_route("/api/worlds/{world_id}/writing/import", "writing/import",
                 post_writing_import),
    _world_route("/api/worlds/{world_id}/codex/vault-sync", "codex/vault-sync",
                 post_vault_sync),
    _world_route("/api/worlds/{world_id}/travel/route", "travel/route",
                 post_travel_route),
    _world_route("/api/worlds/{world_id}/travel/roll", "travel/roll",
                 post_travel_roll),
    _world_route("/api/worlds/{world_id}/travel/itinerary", "travel/itinerary",
                 post_travel_itinerary),
    _world_route("/api/worlds/{world_id}/weather-year/route",
                 "weather-year/route", post_weather_route),
    _world_route("/api/worlds/{world_id}/campaign-battle",
                 "campaign-battle", post_campaign_battle),
    _world_route("/api/worlds/{world_id}/campaign-war",
                 "campaign-war", post_campaign_war),
    _world_route("/api/worlds/{world_id}/campaigns/region-table",
                 "campaigns/region-table", post_campaign_region_table),
    _world_route("/api/worlds/{world_id}/nation-brief/check",
                 "nation-brief/check", post_nation_brief_check),
    _world_route("/api/worlds/{world_id}/nation-brief", "nation-brief",
                 post_nation_brief),
    _world_route("/api/worlds/{world_id}/climate-compare", "climate-compare",
                 post_climate_compare),
    _world_route("/api/worlds/{world_id}/planet-whatif", "planet-whatif",
                 post_planet_whatif),
    _world_route("/api/worlds/{world_id}/climate-review", "climate-review",
                 post_climate_review),
    _world_route("/api/worlds/{world_id}/render-studio/plan",
                 "render-studio/plan", post_render_studio_plan),
    _world_route("/api/worlds/{world_id}/render-studio/preview",
                 "render-studio/preview", post_render_studio_preview),
    _world_route("/api/worlds/{world_id}/render-studio/preview-layers",
                 "render-studio/preview-layers", post_render_studio_preview_layers),
    _world_route("/api/worlds/{world_id}/render-studio/decorate-seas",
                 "render-studio/decorate-seas", post_render_studio_decorate_seas),
    _world_route("/api/worlds/{world_id}/render-studio/flyover",
                 "render-studio/flyover", post_render_flyover),
    _world_route("/api/worlds/{world_id}/render-studio/oblique",
                 "render-studio/oblique", post_render_studio_oblique),
    _world_route("/api/worlds/{world_id}/large-map/preview",
                 "large-map/preview", post_large_map_preview),
    _world_route("/api/worlds/{world_id}/large-map/sheet",
                 "large-map/sheet", post_large_map_sheet),
    _world_route("/api/worlds/{world_id}/large-map/oblique",
                 "large-map/oblique", post_large_map_oblique),
    _world_route("/api/worlds/{world_id}/render-studio/editable-terrain",
                 "render-studio/editable-terrain",
                 post_render_studio_editable_terrain),
    _world_route("/api/worlds/{world_id}/tester-report/preview",
                 "tester-report/preview", post_tester_report_preview),
    _world_route("/api/worlds/{world_id}/tester-report/write",
                 "tester-report/write", post_tester_report_write),
    _world_route("/api/worlds/{world_id}/checkpoint", "checkpoint",
                 post_checkpoint),
    _world_route("/api/worlds/{world_id}/erosion-lab/preview",
                 "erosion-lab/preview", post_erosion_preview),
    _world_route("/api/worlds/{world_id}/coast-lab/try",
                 "coast-lab/try", post_coast_lab_try),
    _world_route("/api/worlds/{world_id}/cataclysm/chronicle",
                 "cataclysm/chronicle", post_cataclysm_chronicle),
    _world_route("/api/worlds/{world_id}/feature-civilization-operation",
                 "feature-civilization-operation",
                 post_feature_civilization_operation),
    _world_route("/api/worlds/{world_id}/feature-class-operation",
                 "feature-class-operation", post_feature_class_operation),
    _world_route("/api/worlds/{world_id}/feature-realm-operation",
                 "feature-realm-operation", post_feature_realm_operation),
    _world_route("/api/worlds/{world_id}/nation-operation",
                 "nation-operation", post_nation_operation),
    _world_route("/api/worlds/{world_id}/nations/preview",
                 "nations/preview", post_nations_preview),
    _world_route("/api/worlds/{world_id}/own-regions",
                 "own-regions", post_own_regions),
    _world_route("/api/worlds/{world_id}/feature-fantasy-operation",
                 "feature-fantasy-operation", post_feature_fantasy_operation),
    _world_route("/api/worlds/{world_id}/feature-route-operation",
                 "feature-route-operation", post_feature_route_operation),
    _world_route("/api/worlds/{world_id}/feature-terrain-operation",
                 "feature-terrain-operation", post_feature_terrain_operation),
    _world_route("/api/worlds/{world_id}/feature-keep-operation",
                 "feature-keep-operation", post_feature_keep_operation),
    _world_route("/api/worlds/{world_id}/river-line-check",
                 "river-line-check", post_river_line_check),
    _world_route("/api/worlds/{world_id}/river-suggestions",
                 "river-suggestions", post_river_suggestions),
    _world_route("/api/worlds/{world_id}/river-branch-check",
                 "river-branch-check", post_river_branch_check),
    _world_route("/api/worlds/{world_id}/river-pick",
                 "river-pick", post_river_pick),
    _world_route("/api/worlds/{world_id}/river-source-trace",
                 "river-source-trace", post_river_source_trace),
    _world_route("/api/worlds/{world_id}/river-services/preview",
                 "river-services/preview", post_river_service_preview),
    _world_route("/api/worlds/{world_id}/lake-suggestions",
                 "lake-suggestions", post_lake_suggestions),
    _world_route("/api/worlds/{world_id}/sculpt-levels", "sculpt-levels",
                 post_sculpt_levels),
    _world_route("/api/worlds/{world_id}/biome-names", "biome-names",
                 post_biome_names),
    _world_route("/api/worlds/{world_id}/detail-sections", "detail-sections",
                 post_detail_sections),
    _world_route("/api/worlds/{world_id}/refined-sculpt-height", "refined-sculpt-height",
                 post_refined_sculpt_height),
    _world_route("/api/worlds/{world_id}/sculpt-review", "sculpt-review",
                 post_sculpt_review),
    _world_route("/api/worlds/{world_id}/sculpt-preview", "sculpt-preview",
                 post_sculpt_preview),
    _world_route("/api/worlds/{world_id}/sculpt-measure", "sculpt-measure",
                 post_sculpt_measure),
    _world_route("/api/worlds/{world_id}/sculpt-quick-look", "sculpt-quick-look",
                 post_sculpt_quick_look),
    _world_route("/api/worlds/{world_id}/continent-sculpt", "continent-sculpt",
                 post_continent_sculpt),
    _world_route("/api/worlds/{world_id}/continent-slope-curve", "continent-slope-curve",
                 post_continent_slope_curve),
    _world_route("/api/worlds/{world_id}/world-slope-curve", "world-slope-curve",
                 post_world_slope_curve),
    _world_route("/api/worlds/{world_id}/region-sculpt", "region-sculpt",
                 post_region_sculpt),
    _world_route("/api/worlds/{world_id}/home-fate", "home-fate", post_home_fate),
    _world_route("/api/worlds/{world_id}/empire-lore", "empire-lore", post_empire_lore),
)


def dispatch_world_action_route(
    path: str,
    *,
    body: Body | None,
    worlds_root: str,
    context: Context | None = None,
) -> RouteResponse | None:
    """Dispatch a registered synchronous world POST, or return None."""

    for route in WORLD_ACTION_ROUTES:
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        world_id = match.group("world_id")
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        return route.adapter(world_id, world_dir, body or {}, context or {})
    return None
