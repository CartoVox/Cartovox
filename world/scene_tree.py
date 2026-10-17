"""Portable scene subtrees with bounded archives and recoverable publication."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import tempfile
import zipfile
from . import scene_projects as scenes, scene_hierarchy as hierarchy
from .manifest import atomic_write_json
from .map_documents import synchronized
from .scene_library_lock import synchronized as library_transaction
from .windows_safe import rename_path

FORMAT = 'atlas-scene-tree'
MAX_ARCHIVE = 24 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_FILES = 10000
ID = re.compile(r'scene_[0-9a-f]{32}')
MARKER = '.tree-import-owner'


@library_transaction(directory='folder')
def recover(folder):
    """Recover under the same cross-process membership lock as publication.

    Only transaction-owned destinations may be removed. A durable commit marker
    distinguishes unfinished publication from cleanup after a successful import.
    """
    folder = Path(folder)
    for staged in sorted(folder.glob('.tree-import-*')):
        if staged.is_symlink() or not staged.is_dir():
            raise ValueError('Invalid scene-tree recovery folder')
        journal = staged / 'transaction.json'
        if journal.exists():
            if journal.is_symlink() or journal.stat().st_size > 16384:
                raise ValueError('Invalid scene-tree recovery record')
            value = json.loads(journal.read_text(encoding='utf-8'))
            ids = value.get('ids') if isinstance(value, dict) else None
            if (not isinstance(value, dict) or value.get('phase') not in ('pending', 'committed') or not isinstance(ids, list)
                    or len(ids) > 100 or any(not isinstance(key, str) or not ID.fullmatch(key) for key in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError('Invalid scene-tree recovery record')
            for identifier in ids:
                target = folder / identifier
                if not target.exists():
                    continue
                marker = target / MARKER
                if (target.is_symlink() or marker.is_symlink() or not marker.is_file()
                        or marker.stat().st_size > 100 or marker.read_text(encoding='utf-8') != staged.name):
                    # Completed cleanup may already have removed some markers.
                    if value['phase'] == 'committed' and not target.is_symlink() and not marker.exists():
                        continue
                    raise ValueError('Scene-tree recovery ownership could not be verified')
                if value['phase'] == 'committed':
                    marker.unlink()
                else:
                    shutil.rmtree(target)
        shutil.rmtree(staged)


def connected(rows, root_id):
    selected, pending = {}, [root_id]
    while pending:
        identifier = pending.pop()
        if identifier in selected:
            continue
        selected[identifier] = rows[identifier]
        pending.extend(row['id'] for row in rows.values()
                       if hierarchy.parent_of(row, rows) == rows[identifier])
    hierarchy.validate_forest(selected)
    return selected


def validate_tree(rows, root_id):
    if root_id not in rows:
        raise ValueError('Scene tree has no root scene')
    if hierarchy.parent_of(rows[root_id], rows):
        raise ValueError('The tree root cannot have an internal parent')
    for identifier, row in rows.items():
        if identifier != root_id and not hierarchy.parent_of(row, rows):
            raise ValueError('Scene tree has a missing or mismatched internal parent')
    if set(connected(rows, root_id)) != set(rows):
        raise ValueError('Scene tree contains disconnected scenes')


def inspect_scene(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > scenes.MAX_FILES or sum(row.file_size for row in entries) > scenes.documents.MAX_STORE_BYTES + scenes.BACKUP_OVERHEAD:
            raise ValueError('A scene exceeds its supported contents')
        if 'scene.json' not in archive.namelist() or archive.getinfo('scene.json').file_size > 4096:
            raise ValueError('Scene tree has invalid scene metadata')
        return json.loads(archive.read('scene.json')), len(entries), sum(row.file_size for row in entries)


@library_transaction
@synchronized
def export_backup(identifier):
    inventory = scenes.listing()
    if any((scenes.root()/key).exists() or (scenes.root()/key).is_symlink() for key in inventory['damaged']):
        raise ValueError('Repair damaged active scene entries before exporting a tree; no branches will be silently skipped.')
    rows = {row['id']:row for row in inventory['scenes']}
    if identifier not in rows:
        raise FileNotFoundError('Scene tree root not found')
    selected = connected(rows, identifier)
    output = io.BytesIO(); manifest = dict(format=FORMAT, version=1, root_id=identifier, scenes=[])
    files = expanded = 0
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_STORED) as archive:
        for key in selected:
            data = scenes.export_backup(key)
            _, count, size = inspect_scene(data); files += count; expanded += size
            if files > MAX_FILES or expanded > MAX_EXPANDED:
                raise ValueError('Scene trees support 10,000 files and 512 MiB expanded. Export smaller branches.')
            filename = f'scenes/{key}.atlas-scene'
            manifest['scenes'].append(dict(id=key, file=filename, sha256=hashlib.sha256(data).hexdigest()))
            archive.writestr(filename, data)
            if output.tell() > MAX_ARCHIVE:
                raise ValueError('Scene trees support 24 MiB. Export smaller branches.')
        archive.writestr('tree.json', json.dumps(manifest))
    if output.tell() > MAX_ARCHIVE:
        raise ValueError('Scene trees support 24 MiB. Export smaller branches.')
    return output.getvalue()


@library_transaction
@synchronized
def import_backup(encoded):
    if not isinstance(encoded, str) or len(encoded) > MAX_ARCHIVE*4//3+4:
        raise ValueError('Scene trees must be at most 24 MiB')
    data = base64.b64decode(encoded, validate=True)
    if len(data) > MAX_ARCHIVE:
        raise ValueError('Scene trees must be at most 24 MiB')
    folder = scenes.root(); folder.mkdir(parents=True, exist_ok=True); recover(folder)
    payloads, originals = {}, {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries=archive.infolist(); names=[row.filename for row in entries]
        if (len(entries)>101 or len(set(names))!=len(names) or 'tree.json' not in names
                or sum(row.file_size for row in entries)>MAX_ARCHIVE
                or archive.getinfo('tree.json').file_size>65536
                or any((row.external_attr>>16)&0o170000==0o120000 for row in entries)):
            raise ValueError('Invalid scene-tree archive contents')
        manifest=json.loads(archive.read('tree.json'))
        if (not isinstance(manifest,dict) or set(manifest)!={'format','version','root_id','scenes'}
                or manifest['format']!=FORMAT or type(manifest['version']) is not int or manifest['version']!=1
                or not isinstance(manifest['scenes'],list) or not 1<=len(manifest['scenes'])<=100
                or not isinstance(manifest['root_id'],str) or not ID.fullmatch(manifest['root_id'])):
            raise ValueError('Choose a CartoVox scene-tree backup (version 1)')
        files=expanded=0
        for entry in manifest['scenes']:
            if (not isinstance(entry,dict) or set(entry)!={'id','file','sha256'}
                    or not isinstance(entry['id'],str) or not ID.fullmatch(entry['id'])
                    or entry['id'] in payloads or entry['file']!=f"scenes/{entry['id']}.atlas-scene"
                    or entry['file'] not in names or not isinstance(entry['sha256'],str)):
                raise ValueError('Invalid scene-tree entry')
            packed=archive.read(entry['file'])
            if len(packed)>scenes.MAX_ARCHIVE or hashlib.sha256(packed).hexdigest()!=entry['sha256']:
                raise ValueError('Scene-tree checksum mismatch')
            original,count,size=inspect_scene(packed);files+=count;expanded+=size
            if files>MAX_FILES or expanded>MAX_EXPANDED:
                raise ValueError('Scene tree exceeds 10,000 files or 512 MiB expanded')
            if not isinstance(original,dict) or original.get('id')!=entry['id']:
                raise ValueError('Scene-tree identity mismatch')
            # Validate references before traversing attacker-controlled metadata.
            hierarchy.reference(original)
            original['parent']=hierarchy.clean(original.get('parent'))
            payloads[entry['id']]=packed; originals[entry['id']]=original
        if set(names)!={'tree.json',*(entry['file'] for entry in manifest['scenes'])}:
            raise ValueError('Unexpected file in scene-tree archive')
    validate_tree(originals,manifest['root_id'])
    if len(list(folder.glob('scene_*')))+len(payloads)>100:
        raise ValueError('The imported tree would exceed 100 active scenes. No scenes were imported.')
    staged=Path(tempfile.mkdtemp(prefix='.tree-import-',dir=folder));ready=staged/'ready';ready.mkdir()
    imported={}; original_pins={}
    try:
        for old_id,packed in payloads.items():
            item=scenes.import_backup(base64.b64encode(packed).decode(),destination_root=ready)
            if old_id!=manifest['root_id']:
                item['name']=originals[old_id]['name']
            imported[old_id]=item
            with zipfile.ZipFile(io.BytesIO(packed)) as archive:
                original_pins[old_id] = json.loads(archive.read('hotspots.json'))['pins'] if 'hotspots.json' in archive.namelist() else []
        for old_id,item in imported.items():
            if old_id!=manifest['root_id']:
                item['parent']=hierarchy.reference(imported[originals[old_id]['parent']['id']])
                item.pop('source_parent',None)
            target=ready/item['id']
            from .scene_hotspots import rebind
            rebind(target, originals, imported, original_pins[old_id])
            atomic_write_json(str(target/'scene.json'),item)
            (target/MARKER).write_text(staged.name, encoding='utf-8')
            if (folder/item['id']).exists():
                raise ValueError('An imported scene identity already exists')
        ids=[item['id'] for item in imported.values()]
        journal=dict(phase='pending',ids=ids)
        atomic_write_json(str(staged/'transaction.json'),journal)
        for identifier in ids:
            rename_path(ready/identifier, folder/identifier)
        atomic_write_json(str(staged/'transaction.json'),{**journal,'phase':'committed'})
        recover(folder)
        return dict(scene=imported[manifest['root_id']],count=len(imported))
    except Exception:
        recover(folder)
        raise
