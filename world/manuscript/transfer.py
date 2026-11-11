"""Scene metadata in CartoVox's writing transfer, separate from reader prose."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import zipfile

from .. import gazetteer
from ..manifest import load_manifest
from .base import MAX_CHAPTER_BYTES, ManuscriptError
from .scenes import MAX_SCENES, normalise_scenes, with_scene_details

TRANSFER_FORMAT = 'cartovox-manuscript-transfer'
TRANSFER_VERSION = 1
MANIFEST_PATH = 'atlas-manuscript-manifest.json'


def world_reference(world_dir):
    """Identity first, portable place identities when a backup changed its id."""
    manifest = load_manifest(world_dir) or {}
    entries = gazetteer.build_gazetteer_index(world_dir)['entries']
    places = [{key: row.get(key) for key in ('id', 'kind', 'name', 'lat', 'lon')}
              for row in sorted(entries, key=lambda row: row['id'])]
    digest = hashlib.sha256(json.dumps(places, sort_keys=True, ensure_ascii=False,
                                      allow_nan=False).encode()).hexdigest()
    path = Path(world_dir) / 'historical_map.json'
    history = hashlib.sha256(path.read_bytes() if path.is_file() else b'').hexdigest()
    return {'id':manifest.get('id'), 'created_at':manifest.get('created_at'), 'places':digest, 'history':history}


def read_transfer(raw):
    """Read our own bounded transfer, or return None for a native Scrivener zip.

    No member is extracted. Invalid metadata fails before the import can
    create a book; a native Scrivener project continues through its binder.
    """
    from ..writing_interchange import MAX_IMPORTED_CHAPTERS, MAX_WRITING_CHARS
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if MANIFEST_PATH not in archive.namelist():
            return None
        if len(entries) > 2 * MAX_IMPORTED_CHAPTERS + 16:
            raise ManuscriptError('The manuscript transfer contains too many files')
        members = {}
        for item in entries:
            if item.is_dir():
                continue
            if item.filename in members:
                raise ManuscriptError('The manuscript transfer contains duplicate file paths')
            members[item.filename] = item
        meta = members[MANIFEST_PATH]
        if meta.file_size > 16 * 1024 * 1024:
            raise ManuscriptError('The manuscript transfer metadata is too large')
        manifest = json.loads(archive.read(meta).decode('utf-8'))
        if not isinstance(manifest, dict) or manifest.get('transfer_format') != TRANSFER_FORMAT:
            raise ManuscriptError('This older writing transfer has no recoverable scene metadata. Import its chapter Markdown or RTF files instead.')
        if manifest.get('transfer_schema_version') != TRANSFER_VERSION:
            raise ManuscriptError('This manuscript transfer version is not supported')
        rows = manifest.get('scene_metadata')
        if not isinstance(rows, list) or not rows or len(rows) > MAX_IMPORTED_CHAPTERS:
            raise ManuscriptError('The manuscript transfer chapter list is invalid')
        sections, seen, total = [], set(), 0
        for row in rows:
            if not isinstance(row, dict):
                raise ManuscriptError('The manuscript transfer chapter metadata is invalid')
            path = row.get('path')
            if not isinstance(path, str) or not path.startswith('cartovox/chapters/') or path.count('/') != 2 or not path.endswith('.md'):
                raise ManuscriptError('The manuscript transfer chapter path is invalid')
            if path in seen or path not in members:
                raise ManuscriptError('The manuscript transfer chapter is missing or duplicated')
            seen.add(path)
            item = members[path]
            if item.file_size > MAX_CHAPTER_BYTES:
                raise ManuscriptError('A manuscript transfer chapter is too large')
            text = archive.read(item).decode('utf-8')
            total += len(text)
            if total > MAX_WRITING_CHARS:
                raise ManuscriptError('The manuscript transfer contains too much writing')
            scenes = row.get('scenes', [])
            if not isinstance(scenes, list) or len(scenes) > MAX_SCENES:
                raise ManuscriptError('The manuscript transfer scene list is invalid')
            # The same validation applies to imported metadata and new edits.
            for card in scenes:
                if not isinstance(card, dict):
                    raise ManuscriptError('The manuscript transfer scene metadata is invalid')
                with_scene_details([], card.get('id'), card)
            clean = normalise_scenes(scenes)
            if len(clean) != len(scenes):
                raise ManuscriptError('The manuscript transfer contains duplicate or invalid scene ids')
            part = row.get('part', '')
            if not isinstance(part, str):
                raise ManuscriptError('The manuscript transfer part title is invalid')
            section = {'title':str(row.get('title') or 'Chapter'), 'markdown':text, 'scenes':clean}
            # The title of a Part the chapter opens comes back with it.
            if part.strip():
                section['part'] = part.strip()
            sections.append(section)
    reference = manifest.get('world_reference') or {}
    if not isinstance(reference, dict):
        raise ManuscriptError('The manuscript transfer world reference is invalid')
    return {'sections':sections, 'world_reference':reference}


def bind_transfer_places(world_dir, prepared):
    """Keep different worlds' coincidentally equal C1 ids from changing canon."""
    reference = prepared.get('world_reference')
    if reference is None:
        return
    current = world_reference(world_dir)
    same_identity = (reference.get('id') and reference.get('created_at') is not None
                     and all(reference.get(key) == current.get(key) for key in ('id', 'created_at')))
    same_places = same_identity or reference.get('places') == current['places']
    same_history = same_identity or reference.get('history') == current['history']
    if same_places and same_history:
        return
    for section in prepared['sections']:
        for scene in section.get('scenes', []):
            if not same_places:
                for key in ('location_id', 'journey_from_id'):
                    if scene.get(key) and not scene[key].startswith('unresolved:'):
                        scene[key] = 'unresolved:' + scene[key]
            if not same_history and scene.get('year') is not None:
                branch = scene.get('history_branch', 'canon')
                if not branch.startswith('unresolved:'):
                    scene['history_branch'] = 'unresolved:' + branch[:89]
    prepared['warnings'] = ['This transfer came from a different world or history. Scene dates and journey choices are kept; review its linked places and history branch before measuring dated journeys. Historical state itself travels in a project backup.']
