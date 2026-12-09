"""Book, scene, continuity and gazetteer reads."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import (
    BinaryResponse,
    FileResponse,
    JsonResponse,
    RouteResponse,
    error_text,
    query_value,
)
from studio_routes.world_read_common import (
    Query,
    document_snapshot_read,
)
from world.ui_text import Text, error_body


def _manuscript_error(exc: Exception) -> JsonResponse:
    from world.manuscript import ManuscriptNotFound

    status = 404 if isinstance(exc, ManuscriptNotFound) else 400
    return JsonResponse({"error": error_text(exc)}, status)


def get_manuscript(_world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """Every book the author is writing in this world, with chapter summaries."""
    from world.manuscript import list_manuscript

    try:
        return JsonResponse(list_manuscript(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_chapter(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """One chapter's text and version, plus its history listing."""
    from world.manuscript import read_chapter

    try:
        return JsonResponse(read_chapter(
            world_dir, query_value(query, "book", ""),
            query_value(query, "chapter", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_history(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """An earlier saved copy of a chapter, never the live file."""
    from world.manuscript import read_history

    try:
        return JsonResponse(read_history(
            world_dir, query_value(query, "book", ""),
            query_value(query, "chapter", ""), query_value(query, "stamp", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_search(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """Matches across a book's prose and chapter planning cards."""
    from world.manuscript import search_book

    try:
        flag = lambda name: str(query_value(query, name, "") or "").lower() in ("1", "true", "yes")  # noqa: E731
        return JsonResponse(search_book(
            world_dir, query_value(query, "book", ""),
            query_value(query, "q", ""), case=flag("case"), whole=flag("whole"), regex=flag("regex")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def _author_gazetteer_index(world_dir: str) -> dict:
    """Extend only the author's search index with pages on all its sheets."""
    from world.gazetteer import build_gazetteer_index
    from world.lore_scope import with_lore

    index = build_gazetteer_index(world_dir)
    if not index.get("ring_system"):
        return with_lore(index, world_dir)

    from world.ring_system import cross_ring_records
    # Root-level written pages keep their original IDs. Sheets may reuse a
    # slug, so their rows carry the same qualifier as the generated dossiers.
    section = with_lore({}, world_dir)
    rows = list(section.get("entries", ()))
    for ring, directory in cross_ring_records(world_dir):
        pages = with_lore({}, directory)
        if pages.get("entries"):
            section = pages
            rid, name = str(ring["id"]), str(ring.get("name") or ring["id"])
            for row in pages["entries"]:
                rows.append({**row, "id": f"ring:{rid}:{row['id']}", "ring_id": rid,
                             "ring_name": name, "search": f"{row['search']} {name.casefold()}"})
    if not rows:
        return index
    return {**index, "entries": [*index["entries"], *rows],
            "kinds": [*index["kinds"], {**section["kinds"][0], "count": len(rows)}],
            "groups": [*index["groups"], *section["groups"]]}


@document_snapshot_read
def get_gazetteer(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """Every named thing in the world, searchable; or the id a bare name means."""
    from world.gazetteer import (
        find_gazetteer_id, search_gazetteer,
    )

    try:
        resolve = query_value(query, "resolve", "")
        if resolve:
            return JsonResponse({
                "name": resolve, "id": find_gazetteer_id(world_dir, resolve)})
        # The author's own lore is searchable here too (world/lore_scope.py),
        # though never part of the index other readers share.
        from world.manifest import shared_reads
        # The summary is read by many of the index's readers; parse it once.
        with shared_reads():
            index = _author_gazetteer_index(world_dir)
        needle = query_value(query, "q", "")
        kind = query_value(query, "kind", "")
        group = query_value(query, "group", "")
        if needle or kind or group or query_value(query, "limit", ""):
            limit = query_value(query, "limit", "40")
            return JsonResponse(search_gazetteer(
                index, needle, kind, group,
                int(limit) if str(limit).isdigit() else 40))
        return JsonResponse(index)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_tags(_world_id: str, world_dir: str, _query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    """Every author tag and the things that carry it (world/author_tags.py)."""
    from world.author_tags import catalog
    try:
        return JsonResponse(catalog(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_omni_search(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """The command palette's search of everything the open world holds:
    places, the Underworld, its cities' streets and shops, characters, lore,
    the Chronicle, the manuscript, saved views and story canvases
    (world/omni_search.py), ranked, grouped and capped, with a snippet each."""
    import time
    from world.manifest import shared_reads
    from world.omni_search import search, shards

    started = time.perf_counter()
    try:
        groups = [part for part in str(query_value(query, "groups", "") or "").split(",") if part]
        with shared_reads():
            if query_value(query, "warm", "") == "1":
                # The palette asks this as it opens, so the first word typed
                # does not wait for the world's search to be read.
                shards(world_dir)
            answer = search(world_dir, query_value(query, "q", ""),
                            limit=query_value(query, "limit", "40") or "40",
                            per_group=query_value(query, "per_group", "6") or "6", groups=groups)
        answer["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return JsonResponse(answer)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


@document_snapshot_read
def get_gazetteer_entry(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """The writer's dossier for one gazetteer id."""
    from world.gazetteer import build_gazetteer_entry
    from world.manifest import shared_reads
    from world.ui_text import sidecars

    entry_id = query_value(query, "id", "")
    if not entry_id:
        return JsonResponse(error_body(Text("A gazetteer id is required")), 400)
    try:
        # Its sentences carry their messages, so the panel says them in the
        # reader's language (world/ui_text.py). A realm's page read the
        # world's summary five times, a third of its time at Sketch; inside
        # shared_reads it is parsed once and held while it is unchanged.
        editing = query_value(query, "edit", "") == "1"

        def build() -> Any:
            with shared_reads():
                dossier = build_gazetteer_entry(world_dir, entry_id, editing=editing)
                # Its neighbours in the web of relations, drawn small on the page
                # (web/gazetteer.js). Only here: the bulk builders (print, the
                # player vault) never pay for the web.
                from world.relations_graph import neighbourhood
                rel_dir, rel_id = world_dir, entry_id
                if dossier.get("ring_id"):
                    from world.ring_system import is_ring_system, ring_dir as resolve_ring_dir
                    if is_ring_system(world_dir):
                        rel_dir = resolve_ring_dir(world_dir, str(dossier["ring_id"]))
                        prefix = f"ring:{dossier['ring_id']}:"
                        if str(rel_id).startswith(prefix):
                            rel_id = str(rel_id)[len(prefix):]
                dossier["relation_graph"] = neighbourhood(rel_dir, rel_id, dossier)
            return sidecars(dossier)

        # Kept by the saved files it is drawn from (world/kept_answers.py).
        from world.kept_answers import kept
        return JsonResponse(kept(world_dir, "gazetteer-entry", build,
                                 parts=[os.path.basename(world_dir), entry_id, "fields" if editing else "page"]))
    except KeyError as exc:
        return JsonResponse({"error": str(exc).strip("'\"")}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


@document_snapshot_read
def get_gazetteer_cards(_world_id: str, world_dir: str, _query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Every realm's, settlement's, culture's and faith's pointer card at
    once (world/gazetteer.py build_gazetteer_cards), so a hover card has its
    arms and facts without waiting for the whole dossier."""
    from world.gazetteer import build_gazetteer_cards
    from world.manifest import shared_reads
    from world.ui_text import sidecars

    try:
        with shared_reads():
            cards = build_gazetteer_cards(world_dir)
        return JsonResponse(sidecars(cards))
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_tongue_figure(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """A tongue's script sheet or the world's tree of tongues, as SVG in the
    reader's language (world/tongue_script.py figure)."""
    from world.tongue_script import figure
    from world.ui_text import language

    tongue = query_value(query, "tongue", "") or ""
    kind = query_value(query, "kind", "script") or "script"
    try:
        body = figure(world_dir, tongue, kind, language(query_value(query, "lang", "en")),
                      query_value(query, "text", "") or "")
        return BinaryResponse(body.encode("utf-8"), "image/svg+xml; charset=utf-8",
                              cache_control="no-store")
    except KeyError as exc:
        return JsonResponse({"error": str(exc).strip("'\"")}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": error_text(exc)}, 400)


def get_tongue_say(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """An English line said in a tongue, word for word (world/phrasebook.py
    gloss); with ``figure=1`` also written in its script and saved as a
    chapter figure."""
    from world.tongue_script import say_figure, say_line

    tongue = query_value(query, "tongue", "") or ""
    text = query_value(query, "text", "") or ""
    try:
        if query_value(query, "figure", "") in ("1", "true"):
            return JsonResponse(say_figure(world_dir, tongue, text))
        return JsonResponse(say_line(world_dir, tongue, text))
    except KeyError as exc:
        return JsonResponse({"error": str(exc).strip("'\"")}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": error_text(exc)}, 400)


def get_tongue_voice(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """A name or a line as a tongue says it, planned for the browser's
    speech synthesiser (world/tongue_voice.py): its IPA, its stressed
    syllables and every sound with its length, formants and pitch. The
    tongue is ``tongue`` (a key or a label) or the one ``realm`` speaks;
    ``ipa`` is a pronunciation already written, said as it is."""
    from world.tongue_voice import world_plan

    text = query_value(query, "text", "") or ""
    candidates = [query_value(query, "tongue", "") or "", query_value(query, "realm", "") or ""]
    try:
        return JsonResponse(world_plan(world_dir, text, candidates, query_value(query, "ipa", "") or ""))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_culture_tree(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """The culture tree and the language tree (world/culture_tree.py):
    generated cultures and tongues, the ones the author added, and the
    ones they hid."""
    from world.culture_tree import view
    from world.ui_text import sidecars

    try:
        return JsonResponse(sidecars(view(world_dir)))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_tongue_studio(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """A tongue's script and grammar studio (world/tongue_studio.py): its
    signs as editable strokes, its grammar with tables of ``noun`` and
    ``verb``, and its cognate tree, in the reader's language."""
    from world.tongue_studio import studio
    from world.ui_text import language

    tongue = query_value(query, "tongue", "") or ""
    try:
        return JsonResponse(studio(world_dir, tongue, language(query_value(query, "lang", "en")),
                                   query_value(query, "noun", "") or "", query_value(query, "verb", "") or ""))
    except KeyError as exc:
        return JsonResponse({"error": str(exc).strip("'\"")}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_tongue_font(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """A tongue's script as a TrueType font to install (world/tongue_font.py),
    with the author's redrawn signs, at ``weight`` light, regular or bold."""
    from world.tongue_font import world_font

    tongue = query_value(query, "tongue", "") or ""
    weight = query_value(query, "weight", "regular") or "regular"
    try:
        raw, _name, _family = world_font(world_dir, tongue, weight)
        return BinaryResponse(raw, "font/ttf", cache_control="no-store")
    except KeyError as exc:
        return JsonResponse({"error": str(exc).strip("'\"")}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_manuscript_links(_world_id: str, world_dir: str, _query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """Vault pages a wiki link can target, for the editor's autocomplete."""
    from world.manuscript import list_link_targets

    try:
        return JsonResponse(list_link_targets(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_figures(_world_id: str, world_dir: str, _query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Maps and city plans a chapter can embed."""
    from world.manuscript import list_figures

    try:
        return JsonResponse(list_figures(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_continuity(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Links without a page and names the world has not heard of, per chapter."""
    from world.manuscript import continuity_report

    try:
        previous = query_value(query, "fingerprint", "")
        if previous:
            from world.manuscript.check_coverage import input_fingerprint
            current = input_fingerprint(world_dir, query_value(query, "book", ""))
            return JsonResponse({"input_fingerprint": current, "fresh": current == previous})
        return JsonResponse(continuity_report(world_dir, query_value(query, "book", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_text(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Every chapter of one book with text and version, for Insights."""
    from world.manuscript import list_book_text

    try:
        return JsonResponse(list_book_text(world_dir, query_value(query, "book", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_glossary(_world_id: str, world_dir: str, query: Query,
                            _params: Mapping[str, str]) -> JsonResponse:
    """The Glossary page of one book: the world pages its chapters link."""
    from world.manuscript.glossary import glossary_rows, glossary_text
    from world.manuscript.book_language import book_language
    from world.manuscript.storage import _book_dir, _load_manifest, _read_text

    try:
        book_dir = _book_dir(world_dir, query_value(query, "book", ""))
        manifest = _load_manifest(book_dir)
        texts = [_read_text(os.path.join(book_dir, row["file"] + ".md")) for row in manifest["chapters"]]
        rows = glossary_rows(world_dir, texts)
        code = book_language(manifest["style"], query_value(query, "lang", ""))
        return JsonResponse({"entries": rows, "text": glossary_text(rows, code)})
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_lifelines(_world_id: str, world_dir: str, _query: Query,
                             _params: Mapping[str, str]) -> JsonResponse:
    """Each character page's born and died years, and the dated scenes they are in."""
    from world.manuscript.links import lifelines

    try:
        return JsonResponse(lifelines(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_scene_context(_world_id: str, world_dir: str, query: Query,
                                 _params: Mapping[str, str]) -> JsonResponse:
    """What the world knows about a scene's place on its day."""
    from world.manuscript.scene_context import scene_context

    try:
        return JsonResponse(scene_context(
            world_dir, query_value(query, "location", ""), query_value(query, "day", None),
            query_value(query, "hour", None), query_value(query, "from", None), query_value(query, "from_day", None),
            mode=query_value(query, 'mode', None), year=query_value(query, 'year', None),
            profile=query_value(query, 'profile', None), party_size=query_value(query, 'party_size', None),
            season=query_value(query, 'season', None),
            history_branch=query_value(query, 'history_branch', None),
            from_year=query_value(query, 'from_year', None), from_hour=query_value(query, 'from_hour', None),
            book=query_value(query, 'book', None), chapter=query_value(query, 'chapter', None),
            scene=query_value(query, 'scene', None), pov=query_value(query, 'pov', None),
            chronology=query_value(query, 'chronology', None), journey_from_id=query_value(query, 'journey_from', None),
            journey_exception=query_value(query, 'journey_exception', None)))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_scene_start(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    from world.manuscript.handoff import review_scene_start
    try:
        options = {'year':query_value(query, 'year'), 'history_branch':query_value(query, 'history_branch', 'canon')} if query_value(query, 'year', '') else {}
        return JsonResponse(review_scene_start(world_dir, query_value(query, 'place', ''), **options))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_scene_map(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> JsonResponse:
    """A relief crop around a scene's place, saved as an embeddable figure."""
    from world.manuscript.scene_map import scene_map

    try:
        return JsonResponse(scene_map(world_dir, query_value(query, "location", ""),
                                      query_value(query, "km", None), query_value(query, "sheet", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_chapter_figure(_world_id: str, world_dir: str, query: Query,
                                  _params: Mapping[str, str]) -> JsonResponse:
    """A chapter's journey or its days on the year, saved as an embeddable figure."""
    from world.manuscript.chapter_figures import chapter_figure

    try:
        return JsonResponse(chapter_figure(world_dir, query_value(query, "kind", ""),
                                           query_value(query, "book", ""), query_value(query, "chapter", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_export(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> RouteResponse:
    """One book, or an ordered omnibus selection, as a supported book document."""
    from world.manuscript import export_book

    try:
        if query_value(query, "books", ""):
            from world.manuscript.omnibus import export_omnibus
            result = export_omnibus(world_dir, query_value(query, "books", ""),
                                    query_value(query, "format", "docx"),
                                    query_value(query, "title", "Omnibus"), query_value(query, "lang", ""))
        elif query_value(query, "format", "docx") == "insights-xlsx":
            from world.manuscript.report_files import export_report
            result = export_report(world_dir, query_value(query, "book", ""),
                                   query_value(query, "report", ""))
        else:
            preset = query_value(query, "preset", "")
            result = export_book(world_dir, query_value(query, "book", ""),
                                 query_value(query, "format", "" if preset else "docx"), preset or None,
                                 query_value(query, "lang", ""))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)
    return FileResponse(result["path"], download_name=result["download_name"],
                        content_type=result["content_type"],
                        remove_after=bool(result.get("temporary")))


def get_manuscript_ebook_check(_world_id: str, world_dir: str, query: Query,
                               _params: Mapping[str, str]) -> JsonResponse:
    """The book's EPUB or Kindle e-book built as the download would be, and
    the problems its structural check (and epubcheck, when installed) finds."""
    from world.manuscript.ebook_check import ebook_report

    try:
        preset = query_value(query, "preset", "")
        return JsonResponse(ebook_report(world_dir, query_value(query, "book", ""),
                                         query_value(query, "format", "" if preset else "epub"),
                                         preset or None, query_value(query, "lang", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)
