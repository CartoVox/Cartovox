"""Permanent local world cards and verified, recoverable compact project archives.

Edition randomness is never derived from a world seed. Draw receipts live outside
world folders; restoring, copying or rebuilding a project cannot reroll its card.
Local editions are collectibles, not centrally verified ownership certificates.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import time
from uuid import uuid4
import zipfile

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import paths
from .document_lock import document_lock
from .manifest import atomic_write_json, load_manifest, read_json
from .scene_library_lock import library_lock
from .windows_safe import rename_path

MARKER = 'collection-card.json'
INDEX = 'collection-archive.json'
ID = re.compile(r'card_[0-9a-f]{32}')
WORLD = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,199}')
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
            or value.get('state') not in ('active','archived','archiving','restoring')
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
    """One receipt per project; old/imported worlds get cards without a new draw."""
    directory = safe_folder(world_dir)
    with transaction(), document_lock(directory):
        manifest = load_manifest(str(directory)) or {}
        if not manifest.get('active_revision') or manifest.get('project_status') not in (None,'completed'):
            return None
        marker = project_marker(directory)
        if marker and manifest.get('collection_card_id') and marker['id']!=manifest['collection_card_id']:
            raise ValueError('The project collection identities disagree; all receipts were kept')
        identifier = marker.get('id') or manifest.get('collection_card_id')
        card=None
        if identifier:
            if not isinstance(identifier,str) or not ID.fullmatch(identifier):
                raise ValueError('The collection identity is damaged; no new draw was made')
            try:
                card = read(identifier)
            except FileNotFoundError:
                # A portable project carries its original receipt. It never
                # receives another edition draw in the receiving library.
                card = dict(receipt_card(marker.get('receipt'),identifier), state='active',
                            world_id=directory.name, origin='imported', archive=None)
        else:
            birth=manifest.get('created_at')
            ticket = manifest.get('collection_discovery')
            if card is None and isinstance(ticket,str) and re.fullmatch(r'[0-9a-f]{32}',ticket):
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
                        try: card=read(reward['id'])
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
            return card  # Copies share a receipt; only recover() finishes journals.
        if 'traits' not in card: card['traits']=measured_traits(discovery_stats(directory,stats))
        card.setdefault('discovery_revision',manifest.get('active_revision'))
        card['world_created_at']=manifest.get('created_at')
        card.update(name=manifest.get('name') or directory.name,seed=manifest.get('seed'),
                    is_favorite=bool(manifest.get('is_favorite')),updated_at=manifest.get('updated_at') or time.time())
        if card['world_id'] != directory.name:
            # Folder naming follows the world after its first build or rename.
            card['world_id'] = directory.name
        folder = card_folder(card['id']); folder.mkdir(exist_ok=True)
        thumbnail = folder/'thumbnail.png'
        if not thumbnail.exists():
            source = next((directory/name for name in ('02_biomes.png','01_relief.png') if (directory/name).is_file()), None)
            if source:
                with Image.open(source) as image:
                    image.thumbnail((720,400)); output=io.BytesIO();image.convert('RGB').save(output,'PNG')
                from .windows_safe import atomic_write_bytes
                atomic_write_bytes(str(thumbnail),output.getvalue())
        write(card)
        portable_marker(directory,card)
        return card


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


def inventory(directory, *, source_directory=None):
    """Every retained byte, including unknown files; reject links before packing."""
    from .storage import classify_path
    result={}; total=0; required_inputs=set()
    config=read_json(str(Path(directory)/'world_config.json'),{}) or {}
    if not isinstance(config,dict):raise ValueError('Invalid saved generation config')
    for field,value in config.items():
        if field.endswith('_path') and isinstance(value,str) and value:
            source=(Path(value) if Path(value).is_absolute() else Path(directory)/value).resolve()
            origin=Path(source_directory or directory).resolve() if Path(value).is_absolute() else Path(directory).resolve()
            if source.is_relative_to(origin):
                required_inputs.add(source.relative_to(origin).as_posix())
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


def _verified(archive_path, expected=None, destination=None):
    """Stream and hash all files, optionally extracting into an unpublished stage."""
    from .project_backup import MAX_FILES, MAX_UNCOMPRESSED_BYTES, REQUIRED
    with zipfile.ZipFile(archive_path) as archive:
        items=archive.infolist(); names=[row.filename for row in items]
        if (len(items)>MAX_FILES+4 or len(set(names))!=len(names)
                or sum(row.file_size for row in items)>MAX_UNCOMPRESSED_BYTES
                or INDEX not in names or archive.getinfo(INDEX).file_size>64*1024*1024):
            raise ValueError('Invalid collection archive inventory')
        document=json.loads(archive.read(INDEX))
        if not isinstance(document,dict):raise ValueError('Invalid collection archive inventory')
        records=document.get('files')
        if document.get('schema_version') != 1 or not isinstance(records,dict) or not {'project/'+name for name in REQUIRED}<=set(records):
            raise ValueError('Incomplete collection archive')
        if expected is not None and records != expected:
            raise ValueError('The saved world changed during archiving; no files were removed')
        if set(names)!={*records,INDEX}:
            raise ValueError('The collection archive contains unexpected files')
        for item in items:
            name=item.filename
            path=PurePosixPath(name)
            if (path.is_absolute() or '\\' in name or ':' in name or '..' in path.parts or str(path)!=name
                    or item.flag_bits&1 or (item.external_attr>>16)&0o170000==0o120000):
                raise ValueError('Unsafe collection archive path or link')
            if name==INDEX: continue
            record=records[name]
            if not isinstance(record,dict) or type(record.get('size')) is not int or not re.fullmatch(r'[0-9a-f]{64}',str(record.get('sha256',''))):
                raise ValueError('Invalid collection archive file record')
            if item.file_size!=record['size']: raise ValueError('Collection archive size mismatch')
            digest=hashlib.sha256(); target=None
            if destination is not None and name.startswith('project/') and not name.startswith('project/linked_scenes/'):
                target=Path(destination)/name[len('project/'):];target.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(item) as source:
                output=target.open('wb') if target else None
                try:
                    while block:=source.read(1024*1024):
                        digest.update(block)
                        if output: output.write(block)
                finally:
                    if output:
                        output.flush();os.fsync(output.fileno());output.close()
            if digest.hexdigest()!=record['sha256']: raise ValueError('Collection archive checksum mismatch')
        if destination is not None:
            for directory,_,_ in os.walk(destination,topdown=False): sync_directory(Path(directory))
        return document


def archive_path(card):
    value=card.get('archive') or {}
    if not isinstance(value,dict):raise ValueError('Invalid collection archive record')
    filename=value.get('file','')
    if not isinstance(filename,str) or not re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',filename):
        raise ValueError('This card has no recoverable archive')
    return safe_folder(card_folder(card['id'])/filename)


def archive_file(card):
    path=archive_path(card)
    if _digest(path)!=card['archive'].get('sha256'): raise ValueError('Collection archive checksum mismatch; the saved archive was kept')
    return path


def recover(card):
    """Resume only owned, journalled operations; never guess that a copy is disposable."""
    directory=world_path(card); staged=directory.parent/('.collection-'+card['id'])
    owner=staged.with_name(staged.name+'.owner')
    if (card['state']=='active' and owner.exists() and not staged.exists()
            and not card.get('cleanup_token') and bound_world(card,directory)):
        # The first writer could stop after creating this marker but before
        # journalling it. Only remove a valid marker for this still-present
        # original world; leave every unreferenced recovery package alone.
        safe_folder(owner)
        value=read_json(str(owner)) if owner.is_file() and owner.stat().st_size<=4096 else None
        if (not isinstance(value,dict) or set(value)!={'card_id','token'}
                or value['card_id']!=card['id'] or not re.fullmatch(r'[0-9a-f]{32}',str(value['token']))):
            raise ValueError('Archive cleanup ownership could not be verified; files were kept')
        owner.unlink();sync_directory(owner.parent)
    if card['state']=='archiving':
        if owner.exists(): require_stage_owner(card,staged)
        if staged.exists():
            require_stage_owner(card,staged)
            if directory.exists(): raise ValueError('Archive recovery found two world folders; both were kept')
            rename_path(staged,directory)
            sync_directory(directory.parent)
        if not directory.exists():
            # Never discard the only remaining recovery copy, even if an
            # external cleanup removed the unpublished original directory.
            _verified(archive_file(card))
            card['state']='archived';write(card)
            return recover(card)
        if not bound_world(card,directory):
            raise ValueError('Archive recovery world identity changed; all files were kept')
        pending=card.get('archive')
        owner.unlink(missing_ok=True)
        if pending and re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',pending.get('file','')):
            (card_folder(card['id'])/pending['file']).unlink(missing_ok=True)
        sync_directory(directory.parent);sync_directory(card_folder(card['id']))
        card.pop('cleanup_token',None)
        card.update(state='active',archive=None);write(card)
    elif card['state']=='restoring' or (card['state']=='active' and card.get('restore_stage')):
        stage,restore_owner=restore_paths(card)
        if bound_world(card,directory):
            return finish_restore(card)
        if card['state']=='active':
            raise ValueError('The restored world is unavailable; its recovery package was kept')
        if stage.exists() or restore_owner.exists():
            require_restore_owner(card,restore_owner)
            if stage.exists():shutil.rmtree(stage)
            restore_owner.unlink(missing_ok=True)
            sync_directory(stage.parent)
        card.pop('restore_stage',None)
        card['state']='archived';write(card)
    elif card['state']=='active' and card.get('archive') and not directory.exists():
        # A prepared backup can be the only surviving copy if its active
        # folder was removed while the confirmation page was closed.
        document=_verified(archive_file(card))
        if document.get('card_id')!=card['id'] or document.get('world_id')!=card['world_id']:
            raise ValueError('Prepared backup identity changed; the package was kept')
        card['state']='archived';write(card)
    if card['state']=='archived' and (staged.exists() or owner.exists()):
        require_stage_owner(card,staged)
        _verified(archive_file(card))
        if staged.exists():shutil.rmtree(staged)
        owner.unlink(missing_ok=True)
        sync_directory(staged.parent)
    return card


def restore_paths(card):
    name=card.get('restore_stage','')
    if not isinstance(name,str) or not re.fullmatch(r'\.collection-restore-[0-9a-f]{32}',name):
        raise ValueError('Invalid restore recovery record')
    return (safe_folder(paths.worlds_root()/name),safe_folder(paths.worlds_root()/(name+'.owner')))


def require_restore_owner(card,owner):
    if not owner.is_file() or owner.stat().st_size>4096 or owner.read_text()!=card['id']:
        raise ValueError('Restore recovery ownership could not be verified; files were kept')


def finish_restore(card):
    """Keep the cleanup journal until both publication and removal are durable."""
    stage,owner=restore_paths(card)
    if stage.exists(): raise ValueError('Restore found two world folders; both were kept')
    if owner.exists(): require_restore_owner(card,owner)
    if not bound_world(card): raise ValueError('Restored world identity changed; the recovery package was kept')
    card['state']='active'
    if card.get('archive'):card['last_archive']=card['archive']
    write(card)  # Publish availability before deleting the redundant backup.
    if card.get('archive'):
        source=archive_path(card)
        if source.exists():archive_file(card).unlink()
        sync_directory(source.parent)
    owner.unlink(missing_ok=True);sync_directory(owner.parent)
    card.update(archive=None)
    card.pop('restore_stage',None);card.pop('cleanup_token',None)
    write(card)
    from .manager import rebuild_index,invalidate_search_index
    rebuild_index();invalidate_search_index()
    return card


def listing(*, active_worlds=()):
    from .manager import list_worlds
    with transaction():
        damaged=[]
        for world in list_worlds():
            if world.get('ready') and world['id'] not in active_worlds:
                try: ensure(paths.worlds_root()/world['id'],stats=world.get('stats'))
                except (OSError,ValueError,TypeError) as exc: damaged.append(dict(world_id=world['id'],error=str(exc)))
        cards=[]
        for path in sorted(root().glob('card_*')):
            try:
                card=recover(read(path.name));directory=world_path(card)
                row=dict(card)
                if card['state']=='active' and not bound_world(card,directory): row['state']='unavailable'
                row['has_thumbnail']=(path/'thumbnail.png').is_file()
                cards.append(row)
            except (OSError,ValueError,zipfile.BadZipFile) as exc: damaged.append(dict(id=path.name,error=str(exc)))
        return dict(cards=cards,damaged=damaged,editions=[dict(name=name,chance_per_10000=end-(EDITIONS[i-1][1] if i else 0)) for i,(name,end) in enumerate(EDITIONS)],
                    note='Edition odds apply to Discover a world only. Local cards are not verified ownership certificates.')


def archive(identifier, *, prepare_only=False):
    from .edit_session import claim
    from .project_backup import export_project_backup
    with transaction():
        card=recover(read(identifier)); directory=world_path(card)
        if card['state']!='active' or not bound_world(card,directory): raise ValueError('Only the original available world can be archived; this card no longer matches that folder')
        with document_lock(directory):
            claim(directory)
            portable_marker(directory,card)
            manifest=load_manifest(str(directory)) or {}
            if manifest.get('id')!=directory.name:
                raise ValueError('The saved world identity does not match its folder; all files were kept. Restore the original folder name before archiving.')
            if manifest.get('project_status') not in (None,'completed') or not manifest.get('active_revision'):
                raise ValueError('Finish the world before archiving it')
            before,total=inventory(directory)
            original_bytes=sum(path.stat().st_size for path in directory.rglob('*') if path.is_file())
            filename='archive-'+uuid4().hex+'.cartovox'; target=card_folder(identifier)/filename
            previous=card.get('archive')
            token=None;owner=None
            try:
                export_project_backup(str(directory),include_cache=True,compact=True,output_path=str(target))
                # The backup already snapshots linked scenes. Add a checked index
                # covering those nested archives and every top-level member too.
                inputs=[]
                config=read_json(str(directory/'world_config.json'),{}) or {}
                with zipfile.ZipFile(target,'a',zipfile.ZIP_DEFLATED) as bundle:
                    # The portable-backup helper omits previous backup ZIPs.
                    # A storage archive retains those too: an older snapshot
                    # may be the author's only copy of an earlier revision.
                    present=set(bundle.namelist())
                    for name in before.keys()-present:
                        bundle.write(directory/name.removeprefix('project/'),name)
                    for field,value in config.items():
                        if not field.endswith('_path') or not isinstance(value,str) or not value:
                            continue
                        source=Path(value) if Path(value).is_absolute() else directory/value
                        source=source.resolve()
                        if not source.is_file():
                            raise ValueError(f'Referenced generation input {field} is missing. Resolve it before archiving; the world was kept.')
                        safe_folder(source)
                        if source.is_relative_to(directory.resolve()):
                            # Native restore keeps the folder ID; portable
                            # import does not. Absolute project-local paths
                            # must travel as relative references as well.
                            if Path(value).is_absolute():
                                inputs.append(dict(field=field,path=source.relative_to(directory.resolve()).as_posix(),
                                                   source=str(source),sha256=_digest(source)))
                            continue
                        relative='.collection-inputs/'+field+'/'+hashlib.sha256(str(source).encode()).hexdigest()[:16]+source.suffix
                        checksum=_digest(source)
                        bundle.write(source,'project/'+relative)
                        inputs.append(dict(field=field,path=relative,source=str(source),sha256=checksum))
                    records={}
                    for row in bundle.infolist():
                        digest=hashlib.sha256()
                        with bundle.open(row) as stream:
                            while block:=stream.read(1024*1024): digest.update(block)
                        records[row.filename]=dict(size=row.file_size,sha256=digest.hexdigest())
                    if not all(records.get(name)==value for name,value in before.items()):
                        raise ValueError('The world changed while it was archived')
                    bundle.writestr(INDEX,json.dumps(dict(schema_version=1,card_id=identifier,world_id=directory.name,files=records,inputs=inputs)))
                with target.open('rb') as stream: os.fsync(stream.fileno())
                _verified(target,records)
                after,_=inventory(directory)
                if any(_digest(row['source'])!=row['sha256'] for row in inputs):
                    raise ValueError('An imported source changed while archiving; the world was kept')
                from .project_backup import MAX_COMPRESSED_BYTES
                if target.stat().st_size > MAX_COMPRESSED_BYTES:
                    raise ValueError('Collection archive exceeds the 20 GiB import limit')
                if after!=before: raise ValueError('The world changed during archiving; no files were removed')
                staged=directory.parent/('.collection-'+identifier)
                owner=staged.with_name(staged.name+'.owner')
                if staged.exists() or owner.exists(): raise ValueError('Archive recovery is required before retrying')
                if not prepare_only:
                    token=uuid4().hex
                    card['cleanup_token']=token
                card.update(state='active' if prepare_only else 'archiving',archive=dict(file=filename,sha256=_digest(target),bytes=target.stat().st_size,
                    original_bytes=original_bytes,saved_bytes=original_bytes-target.stat().st_size,retained_bytes=total))
                write(card)
                if prepare_only:
                    if previous and previous.get('file') != filename and re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',previous.get('file','')):
                        (card_folder(identifier)/previous['file']).unlink(missing_ok=True)
                    return card
                # Journal ownership before creating a marker or moving files.
                # A process exit before this journal leaves no orphan marker
                # that an active card cannot safely recover on its next visit.
                atomic_write_json(str(owner),dict(card_id=identifier,token=token))
                sync_directory(directory.parent)
                rename_path(directory,staged)
                sync_directory(directory.parent)
                if inventory(staged,source_directory=directory)[0]!=before:
                    raise ValueError('The world changed during archive publication; all edits were kept')
                card['state']='archived';write(card)
                shutil.rmtree(staged)
                owner.unlink(missing_ok=True)
                sync_directory(directory.parent)
            except Exception:
                # Once the archive is committed it remains the source of truth;
                # incomplete cleanup is recovered next time the collection opens.
                current=read(identifier)
                if current['state']=='archiving': recover(current)
                if current['state']!='archived':
                    target.unlink(missing_ok=True)
                    if token and owner and owner.is_file() and not owner.is_symlink():
                        if json.loads(owner.read_text())==dict(card_id=identifier,token=token):
                            owner.unlink()
                raise
            if previous and previous.get('file')!=filename:
                old=card_folder(identifier)/previous['file']
                if re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',old.name): old.unlink(missing_ok=True)
            from .manager import rebuild_index, invalidate_search_index
            rebuild_index();invalidate_search_index()
            return card


def restore(identifier):
    with transaction():
        card=recover(read(identifier));directory=world_path(card)
        if card['state']!='archived': raise ValueError('This card is not archived')
        if directory.exists(): raise ValueError('The original world folder is occupied; no existing data was overwritten')
        source=archive_file(card)
        stage_name='.collection-restore-'+uuid4().hex
        staged=paths.worlds_root()/stage_name;owner=paths.worlds_root()/(stage_name+'.owner')
        # Journal before allocating files. A failed journal write leaves no
        # unpublished directories for the user to find and remove manually.
        card.update(state='restoring',restore_stage=stage_name);write(card)
        try:
            with owner.open('x',encoding='utf-8') as stream:
                stream.write(identifier);stream.flush();os.fsync(stream.fileno())
            sync_directory(owner.parent)
            staged.mkdir();sync_directory(staged.parent)
            document=_verified(source,destination=staged)
            retain_scene_snapshots(source,staged,document)
            manifest=load_manifest(str(staged)) or {}
            marker=read_json(str(staged/MARKER),{}) or {}
            if (marker.get('id') != identifier or document.get('card_id')!=identifier or document.get('world_id')!=directory.name
                    or manifest.get('id')!=directory.name or not manifest.get('active_revision')):
                raise ValueError('The archive world identity does not match this card')
            rebind_inputs(staged,document.get('inputs',[]))
            if bool(manifest.get('is_favorite')) != card['is_favorite']:
                from .manifest import update_manifest
                update_manifest(str(staged),{'is_favorite':card['is_favorite']})
            sync_directory(staged)
            rename_path(staged,directory)
            sync_directory(directory.parent)
            # All original maps are restored from saved bytes, never rerolled.
            return finish_restore(card)
        except Exception:
            recover(read(identifier))
            raise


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
    with transaction():
        card=read(identifier);folder=card_folder(identifier)
        color=COLORS[card['edition']]
        image=Image.new('RGB',(800,1080),'#11212b');draw=ImageDraw.Draw(image)
        draw.rounded_rectangle((12,12,787,1067),radius=30,outline=color,width=8)
        if card['edition'] in ('rare','legendary','mythic'):
            # A foil-like frame is keyed to the minted card identity, never its seed.
            phase=int(hashlib.sha256(identifier.encode()).hexdigest()[:4],16)%70
            for offset in range(-1080+phase,800,70):
                draw.line((offset,20,offset+1080,1060),fill='#294453',width=2)
            draw.rounded_rectangle((32,28,768,1052),radius=22,outline=color,width=2)
            draw.rounded_rectangle((36,190,764,599),radius=12,fill='#11212b',outline=color,width=3)
        def font(size):
            try: return ImageFont.truetype(str(paths.resource_root()/'web/vendor/fonts/Archivo-Variable.ttf'),size)
            except OSError: return ImageFont.load_default(size=size)
        def text(y,value,size=36,fill='#edf1e5'):
            value=str(value)
            while draw.textlength(value,font=font(size))>710 and len(value)>1: value=value[:-2]+'…'
            draw.text((45,y),value,font=font(size),fill=fill)
        text(40,'CARTOVOX · WORLD COLLECTION',26,color)
        text(85,card.get('name','World'),52)
        text(158,card['edition'].upper()+' EDITION',32,color)
        thumb=safe_folder(folder/'thumbnail.png')
        if thumb.is_file():
            with Image.open(thumb) as art: image.paste(ImageOps.fit(art.convert('RGB'),(710,380)),(45,205))
        text(610,'Seed '+str(card.get('seed','—')),32)
        for i,trait in enumerate(card.get('traits',[])[:4]):
            text(665+i*58,trait['label']+': '+str(trait['value'])+trait['unit'])
        text(900,'Origin: '+card.get('origin','saved').title(),30)
        text(950,card['id'],22,color)
        text(995,'Local collectible · Geography stays reproducible',24)
        output=io.BytesIO();image.save(output,'PNG');return output.getvalue()


def discard_preview(identifier):
    with transaction():
        card=recover(read(identifier))
        if card['state']!='active': raise ValueError('Only an unused preview can be discarded')
        if card.get('archive'):
            if not bound_world(card):raise ValueError('The original world is unavailable; its prepared backup was kept')
            path=archive_path(card)
            if path.exists():archive_file(card).unlink()
            sync_directory(path.parent)
            card['archive']=None;write(card)
        return card


def rebind_inputs(directory,inputs):
    if not isinstance(inputs,list) or len(inputs)>128: raise ValueError('Invalid archived generation inputs')
    config=read_json(str(Path(directory)/'world_config.json'),{}) or {}
    if not isinstance(config,dict): raise ValueError('Invalid archived generation config')
    from .world_reproduction import MARKER as reproduction_marker
    held=read_json(str(Path(directory)/reproduction_marker))
    held_config=held.get('config') if isinstance(held,dict) and held.get('enabled') is True else None
    held_changed=False
    # Rebinding is a storage relocation, not a new simulation. Keep an
    # already-valid completion seal valid, without certifying stale outputs.
    from . import publication
    seal=read_json(str(Path(directory)/publication.FILENAME))
    seal_changed=False
    if seal is not None:
        verification=publication.verify(directory,seal)
        if not verification['verified']:
            from .storage import classify_path
            missing=verification.get('missing',[])
            if (missing and not verification.get('changed') and not verification.get('added')
                    and all(classify_path(name)=='derived_cache' for name in missing)):
                # Older completion records also sealed generated display
                # pages. Their deliberate cache omission cannot make the
                # retained simulation look like an interrupted generation.
                for name in missing:seal['files'].pop(name)
                seal_changed=True
                verification=publication.verify(directory,seal)
            if not verification['verified']:seal=None
    for row in inputs:
        if not isinstance(row,dict): raise ValueError('Invalid archived generation input')
        field=row.get('field','');relative=row.get('path','')
        if (not isinstance(field,str) or not isinstance(relative,str) or not relative
                or field not in config or not re.fullmatch(r'[a-z_]+_path',field)
                or PurePosixPath(relative).is_absolute() or str(PurePosixPath(relative))!=relative
                or '..' in PurePosixPath(relative).parts or '\\' in relative or ':' in relative):
            raise ValueError('Invalid archived input path')
        path=safe_folder(Path(directory)/relative)
        if not path.is_file() or _digest(path)!=row.get('sha256'): raise ValueError('Archived input checksum mismatch')
        # Relocate only an unchanged, verified input reference. Re-enabling
        # the recipe here would wrongly approve other settings or Sculpt
        # changes made since it was held.
        if isinstance(held_config,dict) and held_config.get(field)==config[field]:
            held_config[field]=relative
            held_changed=True
        config[field]=relative
    if inputs:
        config_path=Path(directory)/'world_config.json'
        atomic_write_json(str(config_path),config)
        if seal is not None:
            seal['files']['world_config.json']=_digest(config_path)
            seal_changed=True
    if held_changed:
        atomic_write_json(str(Path(directory)/reproduction_marker),held)
    if seal is not None and seal_changed:
        atomic_write_json(str(Path(directory)/publication.FILENAME),seal)


def retain_scene_snapshots(source,directory,document):
    """Keep the archived scene bytes while leaving current Scene Studio edits alone.

    Deleting the package must not delete the only snapshot of a scene removed
    or changed while its world was archived. Content-addressed ordinary scene
    backups remain importable, and repeat restores deduplicate identical bytes.
    """
    entries={name:record for name,record in document['files'].items() if name.startswith('project/linked_scenes/')}
    if not entries:return
    folder=safe_folder(Path(directory)/'snapshots'/'collection-scenes');folder.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        for name,record in entries.items():
            if not re.fullmatch(r'project/linked_scenes/scene_[0-9a-f]{32}\.atlas-scene',name):
                raise ValueError('Invalid linked scene recovery path')
            target=folder/(PurePosixPath(name).stem+'-'+record['sha256']+'.atlas-scene')
            if target.exists():
                if _digest(target)!=record['sha256']:raise ValueError('A scene recovery copy conflicts with a saved file; the archive was kept')
                continue
            digest=hashlib.sha256()
            with archive.open(name) as payload,target.open('xb') as output:
                while block:=payload.read(1024*1024):
                    digest.update(block);output.write(block)
                output.flush();os.fsync(output.fileno())
            if digest.hexdigest()!=record['sha256']:raise ValueError('Linked scene recovery checksum mismatch')
    sync_directory(folder);sync_directory(folder.parent)


def sync_directory(directory):
    """Commit journal/rename directory entries before deleting their source."""
    if os.name=='nt': return  # Windows directories do not expose POSIX fsync.
    descriptor=os.open(directory,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def discovery_stats(directory,stats=None):
    """Absent legacy summary fields are unknown, rather than invented zeroes."""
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


def require_stage_owner(card,stage):
    safe_folder(stage)
    owner=safe_folder(stage.with_name(stage.name+'.owner'))
    if not owner.is_file() or owner.stat().st_size>4096:
        raise ValueError('Archive cleanup ownership could not be verified; files were kept')
    value=json.loads(owner.read_text())
    if (not card.get('cleanup_token') or value!={'card_id':card['id'],'token':card['cleanup_token']}):
        raise ValueError('Archive cleanup ownership could not be verified; files were kept')
