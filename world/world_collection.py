"""Permanent local world cards, and archives that are verified project backups.

Edition randomness is never derived from a world seed. Draw receipts live outside
world folders; restoring, copying or rebuilding a project cannot reroll its card.
Local editions are collectibles, not centrally verified ownership certificates.

Archiving writes an ordinary compact project backup into the card's folder,
checks every retained byte against the world, and only then moves the world to
the Trash. Restoring imports that backup into the world's own folder. A card is
committed before the world moves and after it returns, so an exit between two
steps always leaves the world, its package, or both.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import time
from uuid import uuid4
import zipfile

from PIL import Image

from . import paths
from .document_lock import document_lock
from .manifest import atomic_write_json, load_manifest, read_json
from .scene_library_lock import library_lock

MARKER = 'collection-card.json'
ID = re.compile(r'card_[0-9a-f]{32}')
WORLD = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}')
PACKAGE = re.compile(r'archive-[0-9a-f]{32}\.cartovox')
# Integer ranges out of 10,000; exclusive bins, not overlapping odds.
EDITIONS = [('mythic', 1), ('legendary', 11), ('rare', 111), ('uncommon', 2111), ('common', 10000)]
COLORS = dict(standard='#9dada9', common='#b7c6be', uncommon='#73cca5', rare='#70b8ff', legendary='#f5c769', mythic='#db9bff')
SKIP = {'.cartovox-edit-session.json', '.cartovox-documents.lock'}


def root():
    return paths.data_root() / 'world-collection'


def safe_folder(path):
    path = Path(path)
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError('Collection storage cannot use symbolic links')
    return path


@contextmanager
def transaction():
    folder = safe_folder(root())
    folder.mkdir(parents=True, exist_ok=True)
    sync_directory(folder.parent)
    with library_lock(paths.data_root()/'scenes'), document_lock(folder):
        yield folder


def card_folder(identifier):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError('Invalid collection card ID')
    return safe_folder(root()/identifier)


def read(identifier):
    folder = card_folder(identifier)
    path = safe_folder(folder/'card.json')
    if not path.is_file():
        raise FileNotFoundError('Collection card not found')
    if path.stat().st_size > 1024*1024:
        raise ValueError('Damaged collection card')
    value = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(value,dict) or value.get('id') != identifier or value.get('schema_version') != 1
            or not WORLD.fullmatch(str(value.get('world_id', '')))
            or value.get('edition') not in COLORS
            or value.get('state') not in ('active','archived')
            or (value.get('archive') is not None and not isinstance(value['archive'],dict))
            or not isinstance(value.get('name'),str) or len(value['name'])>240
            or type(value.get('is_favorite')) is not bool):
        raise ValueError('Damaged collection card')
    validate_artwork_fields(value)
    return value


def write(card):
    folder = card_folder(card['id']); folder.mkdir(exist_ok=True)
    atomic_write_json(str(folder/'card.json'), card)
    sync_directory(folder)
    sync_directory(root())


def issue_ticket(seed):
    """Only the new discovery-generation route issues these; imports never do."""
    with transaction() as folder:
        tickets = folder/'tickets'; tickets.mkdir(exist_ok=True)
        ticket = uuid4().hex
        atomic_write_json(str(tickets/(ticket+'.json')), dict(seed=seed, issued_at=time.time()))
        sync_directory(tickets);sync_directory(folder)
        return ticket


def measured_traits(stats):
    result = []
    for key, label, unit in [('continent_count','Continents',''), ('island_count','Islands',''),
                              ('land_fraction_pct','Land','%'), ('highest_peak_m','Highest peak',' m')]:
        value = stats.get(key)
        if isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value):
            result.append(dict(label=label, value=round(value,1), unit=unit))
    return result


def project_marker(directory):
    path=safe_folder(Path(directory)/MARKER)
    if not path.exists(): return {}
    if not path.is_file() or path.stat().st_size>1024*1024:
        raise ValueError('The collection receipt is damaged; existing awards were kept')
    marker=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(marker,dict) or not isinstance(marker.get('id'),str) or not ID.fullmatch(marker['id']):
        raise ValueError('The collection receipt is damaged; existing awards were kept')
    return marker


def portable_marker(directory,card):
    portable={key:card[key] for key in ('schema_version','id','edition','origin','created_at','traits','seed','name','discovery_revision') if key in card}
    marker=dict(schema_version=1,id=card['id'],receipt=portable)
    path=Path(directory)/MARKER
    if read_json(str(path))!=marker:
        atomic_write_json(str(path),marker)
        sync_directory(directory)
    # A second project-local pointer can repair a lost marker without guessing
    # from a seed, folder name or second-resolution creation timestamp.
    manifest=load_manifest(str(directory)) or {}
    if manifest.get('collection_card_id')!=card['id']:
        atomic_write_json(str(Path(directory)/'world.json'),dict(manifest,collection_card_id=card['id']))
        sync_directory(directory)


def receipt_card(receipt,identifier):
    if (not isinstance(receipt,dict) or receipt.get('id')!=identifier
            or not isinstance(identifier,str) or not ID.fullmatch(identifier)
            or receipt.get('schema_version')!=1 or receipt.get('edition') not in COLORS):
        raise ValueError('The imported collection receipt is damaged')
    validate_artwork_fields(receipt)
    return dict(receipt)


def validate_artwork_fields(card):
    traits=card.get('traits',[])
    if (not isinstance(traits,list) or len(traits)>32 or any(
            not isinstance(row,dict) or not isinstance(row.get('label'),str)
            or not isinstance(row.get('unit'),str) or len(row['label'])>240 or len(row['unit'])>40
            or not isinstance(row.get('value'),(int,float)) or isinstance(row.get('value'),bool)
            or not math.isfinite(row['value']) for row in traits)
            or not isinstance(card.get('origin','saved'),str)):
        raise ValueError('Damaged collection artwork receipt')


def ensure(world_dir, *, stats=None):
    """One receipt per project; a world without one gets a card without a new draw.

    Called when a build or an import finishes, and when this session edits a
    finished world whose card is missing; it writes only what changed. The
    planet a region world is still being looked for on gets none: it is no
    world of the author's yet, and is deleted if no region is chosen. Its
    card would open it as one, and stay behind after it.
    """
    from .region_worlds import unchosen_host
    directory = safe_folder(world_dir)
    with transaction(), document_lock(directory):
        manifest = load_manifest(str(directory)) or {}
        if not manifest.get('active_revision') or manifest.get('project_status') not in (None,'completed'):
            return None
        if unchosen_host(manifest):
            return None
        marker = project_marker(directory)
        if marker and manifest.get('collection_card_id') and marker['id']!=manifest['collection_card_id']:
            raise ValueError('The project collection identities disagree; all receipts were kept')
        identifier = marker.get('id') or manifest.get('collection_card_id')
        card=stored=None
        if identifier:
            if not isinstance(identifier,str) or not ID.fullmatch(identifier):
                raise ValueError('The collection identity is damaged; no new draw was made')
            try:
                card = read(identifier); stored = dict(card)
            except FileNotFoundError:
                # A portable project carries its original receipt. It never
                # receives another edition draw in the receiving library.
                card = dict(receipt_card(marker.get('receipt'),identifier), state='active',
                            world_id=directory.name, origin='imported', archive=None)
        else:
            birth=manifest.get('created_at')
            ticket = manifest.get('collection_discovery')
            if isinstance(ticket,str) and re.fullmatch(r'[0-9a-f]{32}',ticket):
                ticket_path = safe_folder(root()/'tickets'/(ticket+'.json'))
                if ticket_path.is_file():
                    receipt=json.loads(ticket_path.read_text(encoding='utf-8'))
                    if not isinstance(receipt,dict): raise ValueError('Damaged discovery ticket; no new draw was made')
                    if 'reward' in receipt:
                        reward=receipt.get('reward')
                        reward=receipt_card(reward,reward.get('id') if isinstance(reward,dict) else None)
                        # Always prefer the current catalogue over the original
                        # draw snapshot. Replaying it must never reset an archive
                        # or steal an available world's card for a copied folder.
                        try: card=read(reward['id']); stored=dict(card)
                        except FileNotFoundError: card=reward
                    elif receipt.get('seed') == manifest.get('seed'):
                        card=dict(schema_version=1,id='card_'+uuid4().hex,world_id=directory.name,
                            world_created_at=birth,created_at=time.time(),edition='standard',
                            origin='saved',state='active',archive=None,
                            traits=measured_traits(discovery_stats(directory,stats)),
                            discovery_revision=manifest.get('active_revision'))
                        roll = secrets.randbelow(10000)
                        edition = next(name for name,end in EDITIONS if roll < end)
                        card.update(edition=edition,origin='discovered',ticket=ticket)
                        # Publish the draw before the world marker. A crash
                        # between these writes can only replay the same receipt.
                        atomic_write_json(str(ticket_path),dict(receipt,reward=card))
                        sync_directory(ticket_path.parent)
            if card is None:
                card=dict(schema_version=1,id='card_'+uuid4().hex,world_id=directory.name,
                          created_at=time.time(),edition='standard',origin='saved',state='active',archive=None)
        if card['state'] != 'active' or (card['world_id'] != directory.name and bound_world(card)):
            portable_marker(directory,card)
            return card  # Copies share a receipt; the original keeps the card.
        if 'traits' not in card: card['traits']=measured_traits(discovery_stats(directory,stats))
        card.setdefault('discovery_revision',manifest.get('active_revision'))
        card['world_created_at']=manifest.get('created_at')
        card.update(name=manifest.get('name') or directory.name,seed=manifest.get('seed'),
                    is_favorite=bool(manifest.get('is_favorite')),
                    updated_at=manifest.get('updated_at') or card.get('updated_at') or time.time(),
                    # Folder naming follows the world after its first build or rename.
                    world_id=directory.name)
        folder = card_folder(card['id']); folder.mkdir(exist_ok=True)
        thumbnail = folder/'thumbnail.png'
        if not thumbnail.exists():
            # The clean projection sources first: the saved map PNGs carry
            # the printed map title, which is not the card's to show.
            source = next((directory/name for name in ('projection_sources/02_biomes.png','projection_sources/01_relief.png',
                                                        '02_biomes.png','01_relief.png') if (directory/name).is_file()), None)
            from .ring_system import is_ring_system
            if is_ring_system(directory) or (not source and (directory/'world_data.npz').is_file()):
                from .card_picture import picture, NotPictured
                try:
                    source = io.BytesIO(picture(str(directory), 720))
                except (OSError, KeyError, ValueError, NotPictured):
                    pass  # A partial system can still use its saved root picture.
            if source:
                with Image.open(source) as image:
                    image.thumbnail((720,400)); output=io.BytesIO();image.convert('RGB').save(output,'PNG')
                from .windows_safe import atomic_write_bytes
                atomic_write_bytes(str(thumbnail),output.getvalue())
        if card != stored:
            write(card)
        portable_marker(directory,card)
        return card


def issue_missing(world_dir, *, issue=True):
    """Card a finished world this session is editing, when it has none here.

    Older worlds were built before cards; the Library listing only reads, so
    they get their card the first time this session changes them. A card that
    still names an earlier folder of this world follows it; with ``issue``
    false that is all that happens.
    """
    directory = Path(world_dir)
    if not directory.is_dir():
        return None
    identifier = project_marker(directory).get('id') or (load_manifest(str(directory)) or {}).get('collection_card_id')
    if isinstance(identifier,str) and ID.fullmatch(identifier) and (card_folder(identifier)/'card.json').is_file():
        card = read(identifier)
        if card['world_id'] == directory.name or card['state'] != 'active' or bound_world(card):
            return None
    elif not issue:
        return None
    return ensure(directory)


def world_path(card):
    directory = safe_folder(paths.worlds_root()/card['world_id'])
    if directory.parent != paths.worlds_root():
        raise ValueError('Invalid collection world path')
    return directory


def _digest(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block:=stream.read(1024*1024): digest.update(block)
    return digest.hexdigest()


def inventory(directory):
    """Every retained byte, including unknown files; reject links before packing."""
    from .storage import classify_path
    result={}; total=0; required_inputs=set()
    for source in _inputs(directory).values():
        if source.is_relative_to(Path(directory).resolve()):
            required_inputs.add(source.relative_to(Path(directory).resolve()).as_posix())
    for folder,dirs,files in os.walk(directory):
        for name in dirs+files:
            path=Path(folder)/name
            if path.is_symlink(): raise ValueError('Archive cannot remove a world containing symbolic links')
        for name in files:
            path=Path(folder)/name; relative=path.relative_to(directory).as_posix()
            if (name.startswith('.tmp-') or relative in SKIP
                    or (classify_path(relative)=='derived_cache' and relative not in required_inputs)):
                continue
            size=path.stat().st_size; total+=size
            result['project/'+relative]=dict(size=size,sha256=_digest(path))
    return result,total


def _inputs(directory):
    """The files a rebuild reads, named by the saved generation settings."""
    config=read_json(str(Path(directory)/'world_config.json'),{}) or {}
    if not isinstance(config,dict): raise ValueError('Invalid saved generation config')
    result={}
    for field,value in config.items():
        if field.endswith('_path') and isinstance(value,str) and value:
            result[field]=(Path(value) if Path(value).is_absolute() else Path(directory)/value).resolve()
    return result


def _verify(package, expected):
    """Every retained file is in the package with the bytes the world holds."""
    found={}
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            name=item.filename
            if not name.startswith('project/') or name.startswith('project/linked_scenes/'):
                continue
            digest=hashlib.sha256()
            with archive.open(item) as stream:
                while block:=stream.read(1024*1024): digest.update(block)
            found[name]=dict(size=item.file_size,sha256=digest.hexdigest())
    if found!=expected:
        raise ValueError('The backup does not match the saved world; no files were removed')


def archive_path(card):
    value=card.get('archive') or {}
    if not isinstance(value,dict):raise ValueError('Invalid collection archive record')
    filename=value.get('file','')
    if not isinstance(filename,str) or not PACKAGE.fullmatch(filename):
        raise ValueError('This card has no recoverable archive')
    return safe_folder(card_folder(card['id'])/filename)


def archive_file(card):
    path=archive_path(card)
    if not path.is_file() or _digest(path)!=card['archive'].get('sha256'):
        raise ValueError('Collection archive checksum mismatch; the saved archive was kept')
    return path


def _remove_package(card, record):
    """Delete a package the card no longer names; never the one it still needs."""
    filename=(record or {}).get('file','')
    if not isinstance(filename,str) or not PACKAGE.fullmatch(filename):
        return
    if (card.get('archive') or {}).get('file')==filename:
        raise ValueError('The archive is still in use; it was kept')
    path=safe_folder(card_folder(card['id'])/filename)
    path.unlink(missing_ok=True)
    sync_directory(path.parent)


def recover(card, *, persist=True):
    """Match the card to what an interrupted archive or restore left behind.

    Archive commits the card before moving the world to the Trash, and
    restore publishes the world before committing the card. A world that is
    present therefore always wins, keeping its package as a prepared backup;
    a prepared backup whose world has gone is that world's remaining copy.
    """
    result=dict(card)
    directory=world_path(result)
    present=bound_world(result,directory)
    if result['state']=='archived' and present:
        result['state']='active'
    elif result['state']=='active' and result.get('archive'):
        if not archive_path(result).exists():
            result['archive']=None
        elif not present and not directory.exists():
            result['state']='archived'
    if persist and result!=card:
        write(result)
    return result


def _live(card):
    """A card as the Library shows it: an available world's own name and favourite."""
    row=dict(card)
    directory=world_path(card)
    if card['state']=='active':
        if bound_world(card,directory):
            manifest=load_manifest(str(directory)) or {}
            row.update(name=manifest.get('name') or directory.name,
                       is_favorite=bool(manifest.get('is_favorite')),
                       updated_at=manifest.get('updated_at') or card.get('updated_at'))
        else:
            row['state']='unavailable'
    return row


def listing():
    """Read every card without writing anything, here or in any world."""
    cards=[];damaged=[]
    folder=root()
    for path in (sorted(folder.glob('card_*')) if folder.is_dir() and not folder.is_symlink() else []):
        try:
            row=_live(recover(read(path.name),persist=False))
            row['has_thumbnail']=(path/'thumbnail.png').is_file()
            cards.append(row)
        except (OSError,ValueError,zipfile.BadZipFile) as exc: damaged.append(dict(id=path.name,error=str(exc)))
    return dict(cards=cards,damaged=damaged,editions=[dict(name=name,chance_per_10000=end-(EDITIONS[i-1][1] if i else 0)) for i,(name,end) in enumerate(EDITIONS)],
                note='Edition odds apply to Discover a world only. Local cards are not verified ownership certificates.')


def archive(identifier, *, prepare_only=False):
    """Pack and verify the world; unless preparing, then move it to the Trash."""
    from .edit_session import claim
    from .project_backup import MAX_COMPRESSED_BYTES, export_project_backup
    from .trash import RECEIPT_NAME, move_to_trash
    with transaction():
        card=recover(read(identifier)); directory=world_path(card)
        if card['state']!='active' or not bound_world(card,directory): raise ValueError('Only the original available world can be backed up and removed; this card no longer matches that folder')
        with document_lock(directory):
            claim(directory)
            portable_marker(directory,card)
            manifest=load_manifest(str(directory)) or {}
            if manifest.get('id')!=directory.name:
                raise ValueError('The saved world identity does not match its folder; all files were kept. Restore the original folder name before backing it up.')
            if manifest.get('project_status') not in (None,'completed') or not manifest.get('active_revision'):
                raise ValueError('Finish the world before backing it up')
            for field,source in _inputs(directory).items():
                if not source.is_file():
                    raise ValueError(f'Referenced generation input {field} is missing. Resolve it before archiving; the world was kept.')
                safe_folder(source)
            before,total=inventory(directory)
            original_bytes=sum(path.stat().st_size for path in directory.rglob('*') if path.is_file())
            filename='archive-'+uuid4().hex+'.cartovox'; target=card_folder(identifier)/filename
            previous=card.get('archive')
            committed=False
            try:
                export_project_backup(str(directory),include_cache=True,compact=True,output_path=str(target))
                with zipfile.ZipFile(target,'a',zipfile.ZIP_DEFLATED,allowZip64=True) as bundle:
                    # A portable backup leaves out older backup files and any
                    # rebuild input kept in a cache folder; an archive keeps
                    # every retained byte, since the world itself is removed.
                    for name in sorted(before.keys()-set(bundle.namelist())):
                        bundle.write(directory/name.removeprefix('project/'),name)
                with target.open('rb') as stream: os.fsync(stream.fileno())
                _verify(target,before)
                if target.stat().st_size > MAX_COMPRESSED_BYTES:
                    raise ValueError('Collection archive exceeds the 20 GiB import limit')
                if inventory(directory)[0]!=before: raise ValueError('The world changed during archiving; no files were removed')
                size=target.stat().st_size
                card.update(state='active' if prepare_only else 'archived',archive=dict(file=filename,sha256=_digest(target),bytes=size,
                    original_bytes=original_bytes,saved_bytes=original_bytes-size,retained_bytes=total))
                # From here the verified package is the world's copy.
                write(card);committed=True
            finally:
                if not committed: target.unlink(missing_ok=True)
            _remove_package(card,previous)
            if prepare_only:
                return card
            if move_to_trash(str(directory),directory.name) is None:
                (directory/RECEIPT_NAME).unlink(missing_ok=True)
                card['state']='active';write(card)
                raise ValueError('The world could not be moved to the Trash, so it was kept; its verified backup is ready.')
        from .manager import rebuild_index, invalidate_search_index
        rebuild_index();invalidate_search_index()
        return card


def restore(identifier):
    """Import the verified package into the world's own folder, then free it."""
    from .project_backup import import_project_backup
    with transaction():
        card=recover(read(identifier));directory=world_path(card)
        if card['state']!='archived': raise ValueError('This card is not archived')
        if directory.exists(): raise ValueError('The original world folder is occupied; no existing data was overwritten')
        source=archive_file(card)
        with zipfile.ZipFile(source) as package:
            marker=json.loads(package.read('project/'+MARKER))
            manifest=json.loads(package.read('project/world.json'))
        if (marker.get('id')!=identifier or manifest.get('id')!=directory.name
                or manifest.get('created_at')!=card.get('world_created_at',manifest.get('created_at'))):
            raise ValueError('The archive world identity does not match this card; nothing was restored')
        # All original maps are restored from saved bytes, never rerolled.
        # Only a favourite changed while archived touches world.json.
        changed={} if bool(manifest.get('is_favorite'))==card['is_favorite'] else {'is_favorite':card['is_favorite']}
        import_project_backup(str(source),str(paths.worlds_root()),restore_id=directory.name,
                              manifest_updates=changed)
        _sync_tree(directory)  # Durable before its only other copy is deleted.
        package=card['archive']
        card['state']='active';write(card)
        card['archive']=None
        _remove_package(card,package)
        write(card)
        from .manager import rebuild_index,invalidate_search_index
        rebuild_index();invalidate_search_index()
        return card


def favorite(identifier,value):
    if type(value) is not bool: raise ValueError('Favourite must be true or false')
    with transaction():
        card=read(identifier);directory=world_path(card)
        if card['state']=='active' and bound_world(card,directory):
            from .manager import update_world
            from .edit_session import claim
            with document_lock(directory):
                claim(directory)
                update_world(directory.name,dict(is_favorite=value))
        card['is_favorite']=value;write(card);return card


def card_image(identifier):
    card=_live(read(identifier))
    from .collection_artwork import render_card
    return render_card(card, safe_folder(card_folder(identifier)/'thumbnail.png'))


def discard_preview(identifier):
    with transaction():
        card=recover(read(identifier))
        if card['state']!='active': raise ValueError('Only an unused preview can be discarded')
        if card.get('archive'):
            if not bound_world(card):raise ValueError('The original world is unavailable; its prepared backup was kept')
            package=card['archive']
            card['archive']=None
            _remove_package(card,package)
            write(card)
        return card


def sync_directory(directory):
    """Commit directory entries before a later step relies on them."""
    if os.name=='nt': return  # Windows directories do not expose POSIX fsync.
    descriptor=os.open(directory,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def _sync_tree(directory):
    if os.name=='nt': return  # As sync_directory; Windows flushes on close.
    for folder,_,files in os.walk(directory,topdown=False):
        for name in files:
            descriptor=os.open(os.path.join(folder,name),os.O_RDONLY)
            try: os.fsync(descriptor)
            finally: os.close(descriptor)
        sync_directory(folder)
    sync_directory(Path(directory).parent)


def discovery_stats(directory,stats=None):
    """Absent summary fields are unknown, rather than invented zeroes."""
    from .ring_system import is_ring_system, library_summary
    if is_ring_system(directory):
        totals = (library_summary(directory) or {}).get("totals")
        if not totals:
            return {}
        facts = {"continent_count": totals["continents"], "island_count": totals["islands"],
                 "highest_peak_m": totals["highest_peak_m"]}
        if totals["world_area_km2"]:
            facts["land_fraction_pct"] = 100 * totals["land_area_km2"] / totals["world_area_km2"]
        return facts
    summary=read_json(str(Path(directory)/'world_summary.json'),{}) or {}
    result=dict(stats or summary.get('stats') or {})
    planet=summary.get('planet') or {}
    if 'landmasses' not in summary:
        result.pop('continent_count',None);result.pop('island_count',None)
    missing_land='land_fraction' not in planet
    missing_peak='highest_point_m' not in planet
    if missing_land:result.pop('land_fraction_pct',None)
    if missing_peak:result.pop('highest_peak_m',None)
    if missing_land or missing_peak:
        try:
            import numpy as np
            with np.load(Path(directory)/'world_data.npz',allow_pickle=False) as data:
                land=np.asarray(data['land'],dtype=bool)
                if land.ndim==2 and land.size:
                    if missing_land:
                        weights=np.cos(np.radians(90-(np.arange(land.shape[0])+.5)*180/land.shape[0]))
                        result['land_fraction_pct']=float(np.sum(land*weights[:,None])/np.sum(weights)/land.shape[1]*100)
                    if missing_peak and land.any():
                        elevation=data['elevation']
                        if elevation.shape==land.shape:result['highest_peak_m']=float(np.max(elevation[land]))
        except (OSError,ValueError,KeyError,zipfile.BadZipFile):pass
    return result


def bound_world(card,directory=None):
    directory=directory if directory is not None else world_path(card)
    if not directory.is_dir(): return False
    marker=project_marker(directory)
    manifest=load_manifest(str(directory)) or {}
    pointer=manifest.get('collection_card_id')
    if pointer and pointer!=card['id']:return False
    if card.get('world_created_at') is not None and manifest.get('created_at')!=card['world_created_at']:return False
    return marker.get('id')==card['id'] if marker else pointer==card['id']
