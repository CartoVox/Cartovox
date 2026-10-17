"""Stage linked scenes as one world import; recover only owned publications."""
import base64
import json
import zipfile
from pathlib import Path
import re
import shutil
import tempfile

from . import scene_projects as scenes, scene_hierarchy as hierarchy, scene_hotspots
from .manifest import atomic_write_json
from .scene_library_lock import synchronized as library_transaction
from .world_ids import is_world_id
from .windows_safe import rename_path

MARKER = '.world-import-owner'
PREFIX = '.world-scene-import-'


def owned(target, token):
    marker = target / MARKER
    return (not target.is_symlink() and marker.is_file() and not marker.is_symlink()
            and marker.stat().st_size <= 100 and marker.read_text(encoding='utf-8') == token)


@library_transaction(directory='folder')
def recover(folder):
    """The atomic world-directory rename commits its complete scene set.

    A pending world has no published directory. Once that directory is visible,
    record committed cleanup before removing ownership markers. This also handles
    a process exit between world publication and recording the committed phase.
    The cross-process library transaction also spans the caller's prepare,
    scene publication and atomic world-directory commit.
    """
    folder = Path(folder)
    if folder.is_symlink():
        raise ValueError('Scene library must not be a symbolic link')
    for staged in sorted(folder.glob(PREFIX+'*')):
        if staged.is_symlink() or not staged.is_dir():
            raise ValueError('Invalid world-scene recovery folder')
        journal = staged/'transaction.json'
        if not journal.exists():
            shutil.rmtree(staged)
            continue
        if journal.is_symlink() or journal.stat().st_size > 16384:
            raise ValueError('Invalid world-scene recovery record')
        value = json.loads(journal.read_text(encoding='utf-8'))
        if (not isinstance(value, dict) or set(value) != {'phase','ids','world_directory','world_id','world_stage'}
                or value['phase'] not in ('pending','committed')
                or not isinstance(value['ids'],list) or len(value['ids'])>100
                or any(not isinstance(key,str) or not re.fullmatch(r'scene_[0-9a-f]{32}',key) for key in value['ids'])
                or len(set(value['ids']))!=len(value['ids'])
                or not isinstance(value['world_directory'],str)
                or value['world_directory'] in ('','.','..','scenes')
                or '/' in value['world_directory'] or '\\' in value['world_directory']
                or not is_world_id(value['world_id'])
                or not isinstance(value['world_stage'],str) or not re.fullmatch(r'\.import-[a-zA-Z0-9_-]+',value['world_stage'])):
            raise ValueError('Invalid world-scene recovery record')
        worlds = folder.parent/value['world_directory']
        if worlds.is_symlink() or not worlds.is_dir():
            raise ValueError('World-scene recovery destination is unavailable')
        world = worlds/value['world_id']; unfinished = worlds/value['world_stage']
        if world.exists() or world.is_symlink():
            if not world.is_dir() or (not owned(world,staged.name) and (value['phase']!='committed' or world.is_symlink() or (world/MARKER).exists() or (world/MARKER).is_symlink())):
                raise ValueError('World-scene recovery ownership could not be verified')
            if value['phase']=='pending':
                value['phase']='committed';atomic_write_json(str(journal),value)
        elif value['phase']=='committed':
            raise ValueError('Committed imported world is missing; scene copies were kept')
        for identifier in value['ids']:
            target = folder/identifier
            if not target.exists() and not target.is_symlink():
                continue
            if not owned(target,staged.name):
                if value['phase']=='committed' and not target.is_symlink() and not (target/MARKER).exists() and not (target/MARKER).is_symlink():
                    continue
                raise ValueError('World-scene recovery ownership could not be verified')
            if value['phase']=='committed':
                (target/MARKER).unlink()
            else:
                shutil.rmtree(target)
        if unfinished.exists() or unfinished.is_symlink():
            if not owned(unfinished,staged.name):
                raise ValueError('World-scene staging ownership could not be verified')
            shutil.rmtree(unfinished)
        if value['phase']=='committed' and (world/MARKER).exists():
            (world/MARKER).unlink()
        shutil.rmtree(staged)


def other_world(folder, link):
    """The link again if the library beside ``folder`` holds that exact world.

    A scene linked to another world comes in with a world backup; it is linked
    to that world again only when the same world (id and creation time) is in
    this library. Otherwise it arrives unlinked, keeping the link as its
    original context, as a scene imported on its own does.
    """
    from .manifest import load_manifest
    worlds = Path(folder).parent / 'worlds'
    target = worlds / str(link.get('world_id') or '')
    if (not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', str(link.get('world_id') or ''))
            or worlds.is_symlink() or target.is_symlink() or not target.is_dir()):
        return None
    manifest = load_manifest(str(target)) or {}
    if (manifest.get('id') != link['world_id'] or not manifest.get('active_revision')
            or manifest.get('created_at') != link.get('world_created_at')):
        return None
    return dict(link, world_name=str(manifest.get('name') or link.get('world_name') or '')[:120])


@library_transaction(directory='folder')
def prepare(folder, world_stage, manifest, source_world_id, payloads, originals,
            nested=frozenset(), elsewhere=frozenset()):
    """Validate every scene and graph before publishing any new scene."""
    folder=Path(folder);world_stage=Path(world_stage)
    folder.mkdir(parents=True,exist_ok=True)
    if folder.is_symlink():
        raise ValueError('Scene library must not be a symbolic link')
    recover(folder)
    if len(list(folder.glob('scene_*')))+len(payloads)>100:
        raise ValueError('The imported world would exceed 100 active scenes. No projects were imported.')
    hierarchy.validate_forest(originals)
    staged=Path(tempfile.mkdtemp(prefix=PREFIX,dir=folder));ready=staged/'ready';ready.mkdir()
    value=dict(phase='pending',ids=[],world_directory=world_stage.parent.name,
               world_id=manifest['id'],world_stage=world_stage.name)
    (world_stage/MARKER).write_text(staged.name, encoding='utf-8')
    atomic_write_json(str(staged/'transaction.json'),value)
    imported={}
    try:
        for old_id,packed in payloads.items():
            relink=None
            if old_id in elsewhere:
                relink=other_world(folder,originals[old_id].get('link') or {}) or False
            item=scenes.import_backup(base64.b64encode(packed.read_bytes()).decode(),destination_root=ready,
                world_rebind=(source_world_id,manifest),nested=old_id in nested,elsewhere=relink)
            imported[old_id]=item
        for old_id,item in imported.items():
            parent=hierarchy.parent_of(originals[old_id],originals)
            if parent:
                item['parent']=hierarchy.reference(imported[parent['id']]);item.pop('source_parent',None)
            target=ready/item['id']
            # import_backup has validated and detached active targets. Use those
            # original active pins only; archived source_target links stay detached.
            with zipfile.ZipFile(payloads[old_id]) as archive:
                pins=json.loads(archive.read('hotspots.json'))['pins'] if 'hotspots.json' in archive.namelist() else []
            scene_hotspots.rebind(target,originals,imported,pins)
            if any(pin['target'] and pin['target']['id']==item['id'] for pin in scene_hotspots.read_folder(target)['pins']):
                raise ValueError('An embedded hotspot cannot target its own scene')
            atomic_write_json(str(target/'scene.json'),item)
            (target/MARKER).write_text(staged.name, encoding='utf-8')
            if (folder/item['id']).exists() or (folder/item['id']).is_symlink():
                raise ValueError('An imported scene identity already exists')
        hierarchy.validate_forest({item['id']:item for item in imported.values()})
        value['ids']=[item['id'] for item in imported.values()]
        atomic_write_json(str(staged/'transaction.json'),value)
        return ready,value['ids']
    except Exception:
        recover(folder)
        raise


@library_transaction(directory='folder')
def publish(ready, folder, identifiers):
    for identifier in identifiers:
        rename_path(ready/identifier, Path(folder)/identifier)
