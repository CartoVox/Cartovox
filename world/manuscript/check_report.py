"""Independent continuity check families with explicit coverage."""
from __future__ import annotations

import math
import os
import time
from typing import Any

from . import links
from .base import SCHEMA_VERSION
from .figures import figure_file
from .check_coverage import (CheckedWorld, Coverage, aggregate_coverage,
                             error_message, input_fingerprint, read_json_input)
from .metrics import count_words, suggested_words
from .suggestions import settled as settled_text
from .storage import _book_dir, _load_manifest, _read_text


def _read(task, default=None):
    try:
        return task(), ""
    except Exception as error:  # noqa: BLE001 - prerequisites become unavailable coverage, not empty success
        return default, error_message(error)


def continuity_report(world_dir: str, book: Any) -> dict[str, Any]:
    from .. import gazetteer as gz
    from .scenes import scene_rows_from, split_scenes
    from . import continuity_checks as prose
    from . import prose_claims as claims
    from .canon import Canon, finding_id, load_accepted, load_canon
    from .impact import renamed
    from .journeys import RouteReader, calendar_rows, evaluate, predecessors
    from .removed_places import released_places, removed_place_issues
    from .fact_checks import fact_issues
    from .storage import book_series_facts

    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir, include_missing=True)
    started_fingerprint = input_fingerprint(world_dir, book, manuscript=manifest)
    target_index, targets_error = _read(lambda: links.list_link_targets(world_dir, strict=True), {"targets": []})
    targets = target_index["targets"]
    if target_index.get("truncated"):
        targets_error = "The vault exceeds the link catalogue's limit; some targets were not checked."
    by_title = {str(row["title"]).casefold(): row for row in targets}
    by_path = {str(row["path"]).casefold().removesuffix(".md"): row for row in targets}
    # Checks read the settled text: neither side of a pending suggestion.
    # What is proposed is counted apart and checked once it is accepted.
    texts, text_errors, proposed = {}, {}, {}
    for row in manifest["chapters"]:
        written, text_errors[row["file"]] = _read(
            lambda row=row: _read_text(os.path.join(book_dir, row["file"] + ".md")), "")
        texts[row["file"]] = settled_text(written)
        proposed[row["file"]] = suggested_words(written)
    parsed = {row['file']: split_scenes(texts[row['file']]) for row in manifest['chapters']}
    scene_lists = {
        row['file']: scene_rows_from([
            {'id': segment['id'], 'index': index, 'words': count_words(segment['text'])}
            for index, segment in enumerate(parsed[row['file']])
        ], row.get('scenes')) for row in manifest['chapters']
    }

    def index_input():
        read_json_input(world_dir, "world_summary.json")
        return gz.build_gazetteer_index(world_dir, write_cache=False)

    index, index_error = _read(index_input, {"entries": []})
    # Dated settlements belong to this report, never the shared present-day index.
    entries = list(index["entries"])
    world = CheckedWorld(world_dir)
    world_config, world_error = _read(lambda: world.config, {})
    calendar, calendar_error = _read(lambda: world.calendar, {})
    radius_km = gz._num(world_config.get("radius_km")) or 6371.0
    month_days = gz._num((calendar.get("month") or {}).get("synodic_days")) or 30.0
    year_days = gz._num((calendar.get("year") or {}).get("days")) or gz._num(world_config.get("year_length_days")) or 365.0
    width = gz._num(world_config.get("width")) or 0
    cell_km = 2 * math.pi * radius_km / width if width else 0.0

    def shared_input():
        read_json_input(world_dir, "name_registry.json", optional=True)
        # The vocabulary and character names are prerequisites too; a silently
        # skipped unreadable vault page must not turn a spelling run into success.
        for row in targets:
            _read_text(os.path.join(world_dir, row["path"]))
        return prose.book_context(world_dir, list(texts.values()), entries, [row["title"] for row in targets])

    shared, shared_error = _read(shared_input)

    def facts_input():
        read_json_input(world_dir, "world_lore.json", optional=True)
        read_json_input(world_dir, "historical_map.json", optional=True)
        return claims.PlaceFacts(world_dir, entries)

    facts, facts_error = _read(facts_input)
    canon, canon_error = _read(lambda: load_canon(world_dir, strict=True), Canon())

    def accepted_input():
        read_json_input(book_dir, "continuity_accepted.json", optional=True)
        return load_accepted(world_dir, book)

    accepted, accepted_error = _read(accepted_input, {})

    def rename_input():
        read_json_input(world_dir, "name_registry.json", optional=True)
        return renamed(world_dir)

    pairs, pairs_error = _read(rename_input, [])
    people, people_error = _read(lambda: links._characters_by_name(world_dir), {})
    released_input, released_error = _read(lambda: released_places(world_dir, include_scope=True), ([], ''))
    released, removed_scope = released_input
    live_place_names = {str(name) for entry in entries
                        for name in [entry.get("name"), *(entry.get("aliases") or [])] if name}

    def live_names_input():
        from .removed_places import PLACE_BUCKETS
        saved_names = (world.summary or {}).get("names") or {}
        if not isinstance(saved_names, dict):
            raise ValueError("Invalid saved world names")
        names = set(live_place_names)
        for bucket in PLACE_BUCKETS:
            values = saved_names.get(bucket) or {}
            if not isinstance(values, dict):
                raise ValueError("Invalid saved place-name bucket")
            names.update(name for name in values.values() if isinstance(name, str))
        return names

    live_place_names, saved_summary_error = _read(live_names_input, set())

    def specs_input():
        from .. import names as naming_families
        from ..tongues import specs_from_world_dir
        return {**naming_families.FAMILIES, **specs_from_world_dir(world_dir)}

    specs, specs_error = _read(specs_input, {})

    def history_input():
        read_json_input(world_dir, "historical_map.json", optional=True)
        return links._history_changes(world_dir)

    (endings, renamings), history_error = _read(history_input, ({}, []))
    readings = {"index": index, "world": world, "people": people,
                "specs": specs, "endings": endings, "renamings": renamings}
    previous_scenes = predecessors([(row['file'], None if text_errors[row['file']] else
                                    scene_lists[row['file']])
                                   for row in manifest['chapters']])
    from ..historical_cache import state_at as HistoricalState
    history_states = {}
    for row in manifest['chapters']:
        for scene in scene_lists[row['file']]:
            if scene.get('year') is not None:
                key = scene['year'], scene.get('history_branch', 'canon')
                if key not in history_states:
                    # Read, never changed, by the checks below.
                    history_states[key] = HistoricalState(world_dir, *key, shared=True)
    known_ids = {entry['id'] for entry in entries}
    for state in history_states.values():
        if state.metadata['status'] != 'unavailable':
            for entry in state.entries():
                if entry['id'] not in known_ids:
                    entries.append(entry)
                    known_ids.add(entry['id'])
    if facts:
        facts.history_states = history_states
        for state in history_states.values():
            if state.metadata['status'] == 'unavailable':
                continue
            for entry in state.entries():
                name = entry['name']
                facts.place_ids.setdefault(name.casefold(), entry['id'])
                facts.settlements.setdefault(name.casefold(), {'name':name,'tier':'','realm':None,'port':False,'coast_km':None})
            for realm_id, name in state.realm_names.items():
                fid = f"historical:{state.branch}:{state.year}:{realm_id}"
                facts.realm_names[fid] = name
                facts.realm_by_name.setdefault(name.casefold(), fid)
                facts.realm_by_name.setdefault(claims._bare_the(name).casefold(), fid)
    book_people = set(people)
    book_people.update(str(scene.get("pov") or "").strip() for scenes in scene_lists.values() for scene in scenes)
    # Characters whose given names look alike, read once for the book; each
    # pair is reported where the second of them first appears.
    scene_cast = [str(name) for scenes in scene_lists.values() for scene in scenes
                  for name in [scene.get("pov"), *(scene.get("characters") or [])] if name]
    # Read in the world's own letters, knowing its tongues' given-name forms.
    def reader_input():
        from ..given_forms import family_forms
        by_label = {str(key).casefold(): key for key in specs}
        by_label.update({str(spec.get("label")).casefold(): key for key, spec in specs.items() if spec.get("label")})
        spoken = [by_label[str(value).casefold()] for value in ((world.names or {}).get("languages") or {}).values()
                  if str(value).casefold() in by_label]
        return prose.NameReader(specs, spoken, family_forms(world_dir))

    reader, _reader_error = _read(reader_input, prose.NameReader(specs))

    def page_tongue(row):
        return links.tongue_of(row.get("fields") or {}, specs, world, entries) if specs else None

    lookalike_pairs, lookalike_error = _read(
        lambda: prose.cast_lookalikes(people or {}, scene_cast, reader, page_tongue), [])
    lookalike_seen, lookalike_said = {}, set()
    # Places the book names whose names look alike, the same way.
    place_rows = [(entry.get("id"), [entry.get("name"), *(entry.get("aliases") or [])]) for entry in entries
                  if entry.get("kind") != "characters" and gz.KIND_GROUPS.get(entry.get("kind")) in ("places", "lands", "waters")]
    scene_places = [str(scene.get("location") or "") for scenes in scene_lists.values() for scene in scenes]
    place_pairs, place_pairs_error = _read(
        lambda: prose.place_lookalikes(place_rows, texts.values(), scene_places, reader), [])
    place_seen, place_said = {}, set()
    readings['history_states'] = history_states
    route_reader = RouteReader(world_dir, world)
    # Character facts the earlier books of the series leave standing.
    series, series_error = _read(lambda: book_series_facts(book_dir, manifest), [])
    has_facts = bool(manifest.get("character_facts") or series)
    world_summary, _ = _read(lambda: world.summary, {})
    day_hours = (gz._num((world_summary.get('planet') or {}).get('day_length_hours'))
                 or gz._num(world_config.get('day_length_hours')) or 24.0)
    from ..calendar import hours_in_day
    day_hours = hours_in_day(calendar, day_hours)
    current_names = {str(entry.get("name") or "").casefold() for entry in entries}
    reference_names = current_names | {
        str(alias).casefold() for entry in entries for alias in entry.get("aliases", ())}
    # Setup and payoff threads read across the whole book (threads.py).
    from .threads import book_threads, thread_issues
    threads, threads_error = _read(lambda: book_threads(book_dir, manifest, texts), [])
    thread_found = thread_issues(threads, len(manifest["chapters"])) if not threads_error else {}
    # Each character's arc of beats, read across the book (arcs.py).
    from .arcs import arc_issues
    arc_found, arcs_error = _read(lambda: arc_issues(manifest.get("character_arcs") or [],
                                                     manifest["chapters"], scene_lists), {})
    chapters, misfits = [], set()
    totals = {"unresolved_links": 0, "below_target": 0, "scene_issues": 0,
              "low_confidence": 0, "settled": 0, "accepted": 0}
    last_place = last_dated = None
    for row in manifest["chapters"]:
        text = texts[row["file"]]
        text_error = text_errors[row["file"]]
        coverage = Coverage()
        coverage.add("text", "unavailable" if text_error else "checked", 1, text_error)
        scenes, segments = scene_lists[row['file']], parsed[row['file']]
        labels = {scene["id"]: f"Scene {scene.get('index', 0) + 1}"
                  + (f" · {scene['title']}" if scene.get("title") else "") for scene in scenes}

        def reference_issues():
            unresolved, seen = [], set()
            for match in links._WIKILINK_RE.finditer(text):
                if match.group(1):
                    target = match.group(2).strip()
                    if not links.is_figure_path(target) or not os.path.isfile(figure_file(world_dir, target)):
                        unresolved.append({"target": target, "kind": "figure"})
                    continue
                target = match.group(2).split("#")[0].strip()
                if "::" in target:
                    from ..series_hub import resolve_cross_link
                    cross = resolve_cross_link(world_dir, target)
                    if cross and cross.get("resolved"):
                        continue
                    if target.casefold() not in seen:
                        seen.add(target.casefold())
                        unresolved.append({
                            "target": target,
                            "kind": "series_link",
                            "reason": (cross or {}).get("reason", ""),
                            "suggestions": [],
                        })
                    continue
                lower = target.casefold().removesuffix(".md")
                stem = lower.rsplit("/", 1)[-1]
                resolved = (by_path.get(f"codex/{lower}") or by_path.get(f"codex/_generated/{lower}")
                            or by_path.get(lower) or by_title.get(stem))
                # Named world features have dossiers even when they have no
                # Markdown page. Explicit file paths must still resolve as files.
                world_reference = "/" not in lower and lower in reference_names
                if resolved is None and not world_reference and target.casefold() not in seen:
                    seen.add(target.casefold())
                    unresolved.append({"target": target, "kind": "link",
                                       "suggestions": prose.nearest_titles(stem, (p["title"] for p in targets))})
            return unresolved

        unresolved = coverage.run("references", 1, reference_issues,
                                  blocked=text_error or targets_error or index_error, default=[])
        words = count_words(text)
        below = coverage.run("targets", int(bool(row["target_words"])),
                             lambda: words < row["target_words"], blocked=text_error, default=False)
        dated = sum(scene.get("day") is not None for scene in scenes)
        located = sum(bool(scene.get("location_id")) and scene.get("day") is not None for scene in scenes)
        historical = sum(scene.get("year") is not None for scene in scenes)
        historical_context = [{"scene": scene['id'], "scene_year": scene['year'],
                               "scene_branch": scene.get('history_branch', 'canon'),
                               **history_states[scene['year'], scene.get('history_branch', 'canon')].metadata}
                              for scene in scenes if scene.get('year') is not None]
        unknown_history = [item for item in historical_context if item['status'] in ('unknown', 'unavailable', 'partial')]
        coverage.add('historical_state', 'unavailable' if unknown_history else 'checked' if historical else 'not_applicable',
                     historical, unknown_history[0]['note'] if unknown_history else '',
                     context={"year": unknown_history[0]['scene_year'], "branch": unknown_history[0]['scene_branch']}
                     if unknown_history else None)
        characters = sum(bool(scene.get("pov")) or "[[" in segment["text"]
                         for scene, segment in zip(scenes, segments))
        issues = []
        readings['segments'] = {segment['id']: segment['text'] for segment in segments}
        readings['journey_previous'] = previous_scenes.get(row['file'], {})
        readings['route_reader'] = route_reader
        missing_places = sum(bool(scene.get('location_id')) and scene['location_id'] not in
                             known_ids for scene in scenes)
        for family, eligible, blocked in (
            ("chronology", dated, world_error or calendar_error),
            ("travel", located, index_error or world_error or calendar_error),
            ("climate", located, index_error or world_error or calendar_error),
            ("sky", located, index_error or world_error or calendar_error),
            ("characters", characters, people_error or specs_error or index_error or world_error or calendar_error),
            ("history", historical, history_error or index_error or world_error or calendar_error),
        ):
            issues += coverage.run(family, 1 if text_error else eligible,
                lambda family=family: links.scene_checks(world_dir, text, scenes, family=family, readings=readings),
                blocked=text_error or blocked, default=[])
            if missing_places and family in ('climate', 'sky') and coverage.rows[-1]['status'] == 'checked':
                coverage.rows[-1].update(status='unavailable', checked=max(0, eligible-missing_places),
                    reason='A scene’s linked place no longer exists in the world. Choose its replacement.')
        issues = [issue for issue in issues if issue["kind"] != "name" or issue["message"] not in misfits]
        misfits.update(issue["message"] for issue in issues if issue["kind"] == "name")
        passages = len(segments)
        issues += coverage.run("spelling", 1 if text_error else passages,
            lambda: prose.spelling_issues(segments, labels, shared["names"], shared["vocabulary"], shared["counts"]),
            blocked=text_error or index_error or shared_error or targets_error, default=[])
        issues += coverage.run("variants", 1 if text_error else passages,
            lambda: prose.variant_issues(segments, labels, shared["names"], shared["book_names"], shared["name_counts"]),
            blocked=text_error or index_error or shared_error or targets_error, default=[])
        issues += coverage.run("lookalikes", 1 if text_error else passages if lookalike_pairs else 0,
            lambda: prose.lookalike_issues(segments, labels, row["title"], lookalike_pairs,
                                           lookalike_seen, lookalike_said),
            blocked=text_error or people_error or lookalike_error, default=[])
        issues += coverage.run("place_lookalikes", 1 if text_error else passages if place_pairs else 0,
            lambda: prose.lookalike_issues(segments, labels, row["title"], place_pairs,
                                           place_seen, place_said, kind="lookalike-place"),
            blocked=text_error or index_error or place_pairs_error, default=[])
        journeys, last_place = coverage.run("journeys", 1 if text_error else passages,
            lambda: prose.journey_issues(scenes, segments, labels, entries, radius_km, month_days, last_place,
                                        reader=route_reader, previous_scenes=readings['journey_previous']),
            blocked=text_error or index_error or world_error, default=([], last_place))
        issues += journeys
        years, last_dated = coverage.run("years", 1 if text_error else historical,
            lambda: claims.year_change_issues(scenes, segments, labels, row["title"], last_dated, year_days,
                                              previous_scenes=readings['journey_previous']),
            blocked=text_error or world_error or calendar_error, default=([], last_dated))
        issues += years
        for key, task, blocked in (
            ("distance", lambda: claims.distance_claim_issues(scenes, segments, labels, entries, radius_km, cell_km), index_error or world_error),
            ("realms", lambda: claims.realm_issues(scenes, segments, labels, facts), index_error or facts_error),
            ("kinds", lambda: claims.kind_issues(scenes, segments, labels, facts, shared["vocabulary"]), index_error or facts_error or shared_error),
            ("renames", lambda: claims.renamed_issues(
                [segment for segment in segments if next((scene.get('year') for scene in scenes if scene['id'] == segment['id']), None) is None],
                labels, pairs, current_names), pairs_error or index_error),
        ):
            issues += coverage.run(key, 1 if text_error else passages, task, blocked=text_error or blocked, default=[])
        issues += coverage.run("removed_places", 1 if released_error or text_error else passages if released else 0,
            lambda: removed_place_issues(segments, scenes, labels, released, live_place_names, book_people),
            blocked=text_error or released_error or index_error or people_error or saved_summary_error
                    or shared_error or targets_error, default=[])
        if not released_error:
            coverage.rows[-1]["reason"] = (coverage.rows[-1]["reason"] + ' ' + removed_scope).strip()
        marked = sum(bool(note.get("thread")) for note in row.get("annotations") or [])
        issues += coverage.run("threads", 1 if text_error else marked,
            lambda: thread_found.get(row["file"], []), blocked=text_error or threads_error, default=[])
        beats = sum(beat.get("chapter") == row["file"] for beat in manifest.get("character_arcs") or [])
        issues += coverage.run("arcs", beats, lambda: arc_found.get(row["file"], []),
                               blocked=arcs_error, default=[])
        issues += coverage.run("facts", 1 if text_error else passages if has_facts else 0,
            lambda: fact_issues(manifest, row["file"], segments, labels, series),
            blocked=text_error or series_error, default=[])
        from ..dynasty import succession_issues
        issues += coverage.run("succession", 1 if text_error else passages,
            lambda: succession_issues(world_dir, segments, labels),
            blocked=text_error, default=[])
        coverage.run("canon", 1, lambda: canon, blocked=canon_error)
        coverage.run("accepted", 1, lambda: accepted, blocked=accepted_error)
        journey_context = []
        journey_blocked = bool(text_error or index_error or world_error or calendar_error)
        if not journey_blocked:
            measured = evaluate(scenes, readings['journey_previous'], entries, route_reader,
                                year_days=year_days, day_hours=day_hours)
            journey_context = [{key: value for key, value in item.items() if key != 'result'}
                               | ({'distance_km': item['result']['distance_km'],
                                   'travel_days': item['result']['travel_days']} if 'result' in item else {})
                               for item in measured['results']]
            travel_coverage = next(item for item in coverage.rows if item['id'] == 'travel')
            unavailable = [item for item in journey_context if item['status'] in ('unavailable', 'failed')]
            travel_coverage['checked'] = sum(item['status'] == 'available' for item in journey_context)
            if unavailable:
                travel_coverage.update(status='failed' if any(item['status'] == 'failed' for item in unavailable)
                                       else 'unavailable', reason=unavailable[0]['reason'])
            elif journey_context and not travel_coverage['checked']:
                travel_coverage.update(status='not_applicable', reason=' '.join(dict.fromkeys(
                    item.get('reason', '') for item in journey_context if item.get('reason'))))
        journey_coverage = next(item for item in coverage.rows if item['id'] == 'journeys')
        unknown_routes = [issue for issue in issues if issue.get('journey_status') in ('unavailable', 'failed')]
        if unknown_routes:
            journey_coverage.update(status='failed' if any(issue['journey_status'] == 'failed' for issue in unknown_routes)
                                    else 'unavailable', reason=unknown_routes[0]['message'])
        def journey_key(issue):
            route = issue.get('route') or {}
            return (issue.get('scene'), *(route.get(key) for key in ('from', 'to', 'mode', 'season', 'profile')))
        dated_journeys = {journey_key(issue) for issue in issues if issue['kind'] == 'travel'}
        issues = [issue for issue in issues if issue['kind'] != 'distance' or journey_key(issue) not in dated_journeys]
        position = {scene["id"]: scene.get("index", 0) for scene in scenes}
        open_issues, settled, kept_out = [], [], []
        for issue in sorted(issues, key=lambda item: position.get(item.get("scene"), 0)):
            issue["scene_index"] = position.get(issue.get("scene"))
            issue["chapter"] = row["file"]
            if issue["kind"] == "order" and row["title"] not in issue.get("subjects", []):
                issue.setdefault("subjects", []).append(row["title"])
            issue["id"] = finding_id(issue, row["file"])
            issue["actions"] = links._finding_actions(issue, row["file"])
            if issue["id"] in accepted:
                kept_out.append(issue)
                continue
            settled_by = canon.settles(issue)
            if settled_by:
                issue["settled"] = settled_by
                settled.append(issue)
                continue
            open_issues.append(issue)
        totals["unresolved_links"] += len(unresolved)
        totals["below_target"] += int(below)
        totals["scene_issues"] += len(open_issues)
        totals["low_confidence"] += sum(issue["confidence"] == "low" for issue in open_issues)
        totals["settled"] += len(settled)
        totals["accepted"] += len(kept_out)
        chapters.append({"file": row["file"], "title": row["title"], "status": row["status"],
            "words": words if not text_error else None, "suggested_words": proposed[row["file"]],
            "target_words": row["target_words"], "below_target": below,
            "unresolved_links": unresolved, "scene_issues": open_issues, "settled": settled, "accepted": kept_out,
            "coverage": coverage.rows, "complete": coverage.complete, "journeys": journey_context,
            "journey_calendar": calendar_rows(scenes, readings['journey_previous'], entries, journey_context,
                                             year_days=year_days, day_hours=day_hours, blocked=journey_blocked),
            "historical_context": historical_context})
    fingerprint = input_fingerprint(world_dir, book, manuscript=manifest)
    changed = fingerprint != started_fingerprint
    return {"schema_version": SCHEMA_VERSION, "book": os.path.basename(book_dir), "title": manifest["title"],
        "checked_at": int(time.time()), "input_fingerprint": started_fingerprint,
        "fresh": not changed, "totals": totals, "coverage": aggregate_coverage(chapters),
        "canon": {"log": "codex/Continuity_Log.md", "statements": len(canon)}, "chapters": chapters}
