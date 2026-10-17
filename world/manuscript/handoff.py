"""Review and atomically start a manuscript scene at a durable world place."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time

from .. import gazetteer as gz
from ..manifest import load_manifest
from .base import MANIFEST_NAME, STYLE_DEFAULTS, MAX_CHAPTER_BYTES, ManuscriptConflict, ManuscriptError, ManuscriptNotFound
from .books import list_manuscript, read_chapter
from .storage import (locked_write, _book_dir, _novels_root, _load_manifest, _save_manifest, _read_text,
                      _atomic_write_text, _normalise_chapter, _find_chapter, _version,
                      _record_history, clean_title)
from .scenes import (SCENE_FIELDS, clean_scene_id, next_scene_id,
                     scene_marker, split_scenes, with_scene_details)
from ..windows_safe import replace_file

PLACE_KINDS = {'cities', 'realms', 'continents', 'oceans', 'waters', 'lakes', 'rivers', 'ranges', 'powers'}


def _place(world_dir, place_id, *, year=None, history_branch='canon'):
    entry = next((row for row in gz.build_gazetteer_index(world_dir)['entries']
                  if row['id'] == str(place_id)), None)
    from ..historical_cache import state_at as HistoricalState
    from ..historical_state import scene_year
    try:
        dated = scene_year(year)
    except ValueError as error:
        raise ManuscriptError(str(error)) from error
    historical = HistoricalState(world_dir, dated, history_branch) if dated is not None else None
    if historical:
        if historical.metadata['status'] == 'unavailable':
            raise ManuscriptNotFound(historical.metadata['note'])
        row = historical.place(str(place_id))
        if row:
            if row.get('presence') == 'absent':
                raise ManuscriptNotFound('This settlement did not stand in the reviewed historical year.')
            entry = {'id':f"cities:{row['id']}", 'kind':'cities', 'name':row['name'], 'lat':row['lat'], 'lon':row['lon']}
    if not entry or entry.get('kind') not in PLACE_KINDS:
        raise ManuscriptNotFound('This place is unavailable. Keep its reference for review; no other place was substituted.')
    fields = {key: entry.get(key) for key in ('id', 'name', 'kind', 'lat', 'lon')}
    fields['revision'] = (load_manifest(world_dir) or {}).get('active_revision')
    if historical:
        fields['history'] = historical.metadata
        stamps = []
        for name in ('historical_map.json', 'history_run.json', 'history_eras.json', 'history_parcels.npz', 'world_features.geojson'):
            try:
                stat = os.stat(os.path.join(world_dir, name))
                stamps.append((name, stat.st_size, stat.st_mtime_ns, stat.st_ino))
            except FileNotFoundError:
                stamps.append((name, 'missing'))
        fields['history_inputs'] = stamps
    token = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    return fields, token


def review_scene_start(world_dir, place_id, *, year=None, history_branch='canon'):
    place, token = _place(world_dir, place_id, year=year, history_branch=history_branch)
    books = list_manuscript(world_dir)['books']
    for book in books:
        directory = _book_dir(world_dir, book['id'])
        book['manifest_version'] = _version(_read_text(os.path.join(directory, MANIFEST_NAME)))
        for row in book['chapters']:
            row['version'] = _version(_read_text(os.path.join(directory, row['file'] + '.md')))
    from ..historical_state import choices
    return {'place': place, 'place_fingerprint': token, 'books': books, 'history_branches': choices(world_dir)}


@locked_write
def start_scene(world_dir, command):
    """Commit only after every reference, destination and version is checked."""
    supplied = command.get('details') or {}
    if not isinstance(supplied, dict):
        raise ManuscriptError('Scene details must be an object')
    historical_options = {'year':supplied.get('year'), 'history_branch':supplied.get('history_branch') or 'canon'}
    if supplied.get('chronicle_event_id'):
        from ..chronicle_connections import find_event
        try:
            find_event(world_dir, supplied['chronicle_event_id'],
                       supplied.get('chronicle_event_branch') or historical_options['history_branch'])
        except KeyError as error:
            raise ManuscriptNotFound(str(error)) from error
    place, token = _place(world_dir, command.get('place_id'), **historical_options)
    if token != command.get('place_fingerprint'):
        raise ManuscriptConflict('The place changed after review. Review its current identity and try again.', {})
    new_book, new_chapter = bool(command.get('new_book')), bool(command.get('new_chapter'))
    book = clean_title(command.get('book'), what='Book')
    chapter = clean_title(command.get('chapter'), what='Chapter')
    directory = _book_dir(world_dir, book, must_exist=not new_book)
    if new_book and os.path.exists(directory):
        raise ManuscriptError('A book with that name already exists')
    if new_book and not new_chapter:
        raise ManuscriptError('A new book needs a new chapter')
    manifest_path = os.path.join(directory, MANIFEST_NAME)
    manifest_before = None if new_book else _read_text(manifest_path)
    if not new_book and _version(manifest_before) != command.get('manifest_version'):
        raise ManuscriptConflict('The destination changed after review. Review it again before starting the scene.', {})
    now = int(time.time())
    manifest = ({'title':book, 'created_at':now, 'style':dict(STYLE_DEFAULTS), 'chapters':[]}
                if new_book else _load_manifest(directory))
    path = os.path.join(directory, chapter + '.md')
    if new_chapter:
        if os.path.exists(path) or any(row['file'].casefold() == chapter.casefold() for row in manifest['chapters']):
            raise ManuscriptError('A chapter with that name already exists')
        row = _normalise_chapter({'file':chapter, 'title':chapter, 'updated_at':now})
        manifest['chapters'].append(row)
        previous = text = ''
    else:
        row = _find_chapter(manifest, chapter)
        path = os.path.join(directory, row['file'] + '.md')
        chapter = row['file']
        previous = text = _read_text(path)
        if _version(text) != command.get('base_version'):
            raise ManuscriptConflict('This chapter changed after review. Your existing prose was kept.', read_chapter(world_dir, book, chapter))
    wanted = str(command.get('scene') or '')
    if wanted:
        scene = clean_scene_id(wanted)
        if not any(segment['id'] == scene for segment in split_scenes(text)):
            raise ManuscriptNotFound('The selected scene is no longer in this chapter. Review the destination again.')
    elif new_chapter or (not text.strip() and not row.get('scenes')):
        scene = next_scene_id(text, row.get('scenes'))
        text = scene_marker(scene) + '\n\n'
    else:
        scene = next_scene_id(text, row.get('scenes'))
        text = text.rstrip() + '\n\n' + scene_marker(scene) + '\n\n'
    if len(text.encode()) > MAX_CHAPTER_BYTES:
        raise ManuscriptError('This chapter has no room for another scene marker')
    supplied = command.get('details') or {}
    if not isinstance(supplied, dict):
        raise ManuscriptError('Scene details must be an object')
    details = {key: value for key, value in supplied.items() if key in SCENE_FIELDS}
    details.update(location_id=place['id'], location=place['name'])
    row['scenes'] = with_scene_details(row.get('scenes'), scene, details)
    card = next(item for item in row['scenes'] if item['id'] == scene)
    world = gz._World(world_dir)
    calendar, config = world.calendar, world.config
    day_hours = gz._num((world.summary.get('planet') or {}).get('day_length_hours')) or gz._num(config.get('day_length_hours')) or 24
    for key, limit in (('day', gz._num((calendar.get('year') or {}).get('days')) or gz._num(config.get('year_length_days')) or 365),
                       ('hour', day_hours)):
        if details.get(key) not in (None, ''):
            value = card.get(key)
            if value is None or not (1 <= value <= limit if key == 'day' else 0 <= value < limit):
                raise ManuscriptError(f'Choose a valid {key} in this world’s calendar')
    if details.get('year') not in (None, '') and card.get('year') is None:
        raise ManuscriptError('Choose a valid year')
    if details.get('journey_from_id'):
        _place(world_dir, details['journey_from_id'], **historical_options)
    row['updated_at'] = now
    root = _novels_root(world_dir)
    os.makedirs(root, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.scene-start-', dir=root) as staging:
        staged_book = os.path.join(staging, 'book')
        os.mkdir(staged_book)
        _atomic_write_text(os.path.join(staged_book, chapter + '.md'), text)
        _save_manifest(staged_book, manifest)
        # Protect the last interval between review and publication too.
        if _place(world_dir, place['id'], **historical_options)[1] != token:
            raise ManuscriptConflict('The place changed while preparing the scene. Review it again.', {})
        if new_book:
            os.mkdir(directory)  # claim the destination without replacing an existing book
            published = []
            try:
                # Windows cannot replace an existing directory, even an empty
                # one. Publish the two staged files inside our claimed folder.
                for name in (chapter + '.md', MANIFEST_NAME):
                    target = os.path.join(directory, name)
                    replace_file(os.path.join(staged_book, name), target)
                    published.append(target)
            except BaseException:
                for target in published:
                    os.unlink(target)
                os.rmdir(directory)
                raise
        else:
            if _read_text(manifest_path) != manifest_before or (not new_chapter and _read_text(path) != previous):
                raise ManuscriptConflict('The destination changed while preparing the scene. Existing writing was kept.', {})
            if text != previous and not new_chapter:
                _record_history(directory, chapter, previous)
            published = []
            try:
                for source, target in ((os.path.join(staged_book, chapter + '.md'), path),
                                       (os.path.join(staged_book, MANIFEST_NAME), manifest_path)):
                    replace_file(source, target)
                    published.append(target)
            except BaseException:
                if path in published:
                    if new_chapter:
                        os.unlink(path)
                    else:
                        _atomic_write_text(path, previous)
                if manifest_path in published:
                    _atomic_write_text(manifest_path, manifest_before)
                raise
    return {'book':book, 'chapter':chapter, 'scene':scene, 'place':place}
