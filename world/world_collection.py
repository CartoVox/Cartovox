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
            or not isinstance(value.get('name'),str) or len(value['name'])>240
            or type(value.get('is_favorite')) is not bool):
        raise ValueError('Damaged collection card')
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


def ensure(world_dir, *, stats=None):
    """One receipt per project; old/imported worlds get cards without a new draw."""
    directory = safe_folder(world_dir)
    with transaction(), document_lock(directory):
        manifest = load_manifest(str(directory)) or {}
        if not manifest.get('active_revision') or manifest.get('project_status') not in (None,'completed'):
            return None
        marker = read_json(str(safe_folder(directory/MARKER)), {}) or {}
        identifier = marker.get('id')
        if isinstance(identifier,str) and ID.fullmatch(identifier):
            try:
                card = read(identifier)
            except FileNotFoundError:
                # A portable project carries its original receipt. It never
                # receives another edition draw in the receiving library.
                card = marker.get('receipt')
                if not isinstance(card,dict) or card.get('id') != identifier or card.get('edition') not in COLORS:
                    raise ValueError('The imported collection receipt is damaged')
                card = dict(card, state='active', world_id=directory.name, origin='imported', archive=None)
            if card['state'] == 'archived' or (card['world_id'] != directory.name and bound_world(card)):
                return card  # A copy shares its original card, never a new award.
        else:
            identifier = 'card_'+uuid4().hex
            card = dict(schema_version=1,id=identifier,world_id=directory.name,
                        created_at=time.time(),edition='standard',origin='saved',state='active',archive=None)
            ticket = manifest.get('collection_discovery')
            if isinstance(ticket,str) and re.fullmatch(r'[0-9a-f]{32}',ticket):
                ticket_path = safe_folder(root()/'tickets'/(ticket+'.json'))
                receipt = read_json(str(ticket_path),{}) or {}
                if ticket_path.is_file() and 'seed' in receipt and receipt['seed'] == manifest.get('seed'):
                    if receipt.get('reward'):
                        card = receipt['reward']
                    else:
                        roll = secrets.randbelow(10000)
                        edition = next(name for name,end in EDITIONS if roll < end)
                        card.update(edition=edition,origin='discovered',ticket=ticket)
                        # Publish the draw before the world marker. A crash
                        # between these writes can only replay the same receipt.
                        atomic_write_json(str(ticket_path),dict(receipt,reward=card))
                        sync_directory(ticket_path.parent)
            card['traits'] = measured_traits(discovery_stats(directory,stats))
            card['discovery_revision'] = manifest.get('active_revision')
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
        portable={key:card[key] for key in ('schema_version','id','edition','origin','created_at','traits','seed','name','discovery_revision') if key in card}
        marker_value=dict(schema_version=1,id=card['id'],receipt=portable)
        if marker != marker_value:
            atomic_write_json(str(directory/MARKER),marker_value)
            sync_directory(directory)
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


def inventory(directory):
    """Every retained byte, including unknown files; reject links before packing."""
    from .storage import classify_path
    result={}; total=0
    for folder,dirs,files in os.walk(directory):
        for name in dirs+files:
            path=Path(folder)/name
            if path.is_symlink(): raise ValueError('Archive cannot remove a world containing symbolic links')
        for name in files:
            path=Path(folder)/name; relative=path.relative_to(directory).as_posix()
            if (name.startswith('.tmp-') or relative in SKIP
                    or classify_path(relative)=='derived_cache'):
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


def archive_file(card):
    value=card.get('archive') or {}
    filename=value.get('file','')
    if not re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',filename):
        raise ValueError('This card has no recoverable archive')
    path=safe_folder(card_folder(card['id'])/filename)
    if _digest(path)!=value.get('sha256'): raise ValueError('Collection archive checksum mismatch; the saved archive was kept')
    return path


def recover(card):
    """Resume only owned, journalled operations; never guess that a copy is disposable."""
    directory=world_path(card); staged=directory.parent/('.collection-'+card['id'])
    owner=staged.with_name(staged.name+'.owner')
    if card['state']=='archiving':
        if owner.exists(): require_stage_owner(card,staged)
        if staged.exists():
            require_stage_owner(card,staged)
            if directory.exists(): raise ValueError('Archive recovery found two world folders; both were kept')
            rename_path(staged,directory)
            sync_directory(directory.parent)
        pending=card.get('archive')
        card.pop('cleanup_token',None)
        card.update(state='active',archive=None);write(card)
        owner.unlink(missing_ok=True)
        if pending and re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',pending.get('file','')):
            (card_folder(card['id'])/pending['file']).unlink(missing_ok=True)
    elif card['state']=='restoring':
        stage_name=card.get('restore_stage','')
        if stage_name:
            if not re.fullmatch(r'\.collection-restore-[0-9a-f]{32}',stage_name):
                raise ValueError('Invalid restore recovery record')
            stage=safe_folder(paths.worlds_root()/stage_name)
            owner=paths.worlds_root()/(stage_name+'.owner')
            if stage.exists():
                if not owner.is_file() or owner.is_symlink() or owner.read_text()!=card['id']:
                    raise ValueError('Restore recovery ownership could not be verified; files were kept')
                shutil.rmtree(stage)
            owner.unlink(missing_ok=True)
        card.pop('restore_stage',None)
        marker=read_json(str(directory/MARKER),{}) or {}
        card['state']='active' if directory.is_dir() and marker.get('id')==card['id'] else 'archived'
        write(card)
    if card['state']=='archived' and staged.exists():
        require_stage_owner(card,staged)
        _verified(archive_file(card))
        shutil.rmtree(staged)
        owner.unlink(missing_ok=True)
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
            manifest=load_manifest(str(directory)) or {}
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
                        if source.is_relative_to(directory.resolve()): continue
                        if not source.is_file():
                            raise ValueError(f'Referenced generation input {field} is missing. Resolve it before archiving; the world was kept.')
                        safe_folder(source)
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
                    atomic_write_json(str(owner),dict(card_id=identifier,token=token))
                    sync_directory(directory.parent)
                    card['cleanup_token']=token
                card.update(state='active' if prepare_only else 'archiving',archive=dict(file=filename,sha256=_digest(target),bytes=target.stat().st_size,
                    original_bytes=original_bytes,saved_bytes=original_bytes-target.stat().st_size,retained_bytes=total))
                write(card)
                if prepare_only:
                    if previous and previous.get('file') != filename and re.fullmatch(r'archive-[0-9a-f]{32}\.cartovox',previous.get('file','')):
                        (card_folder(identifier)/previous['file']).unlink(missing_ok=True)
                    return card
                rename_path(directory,staged)
                sync_directory(directory.parent)
                card['state']='archived';write(card)
                shutil.rmtree(staged)
                owner.unlink(missing_ok=True)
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
        owner.write_text(identifier);staged.mkdir()
        card.update(state='restoring',restore_stage=stage_name);write(card)
        try:
            document=_verified(source,destination=staged)
            manifest=load_manifest(str(staged)) or {}
            marker=read_json(str(staged/MARKER),{}) or {}
            if (marker.get('id') != identifier or document.get('card_id')!=identifier or document.get('world_id')!=directory.name
                    or manifest.get('id')!=directory.name or not manifest.get('active_revision')):
                raise ValueError('The archive world identity does not match this card')
            rebind_inputs(staged,document.get('inputs',[]))
            if bool(manifest.get('is_favorite')) != card['is_favorite']:
                from .manifest import update_manifest
                update_manifest(str(staged),{'is_favorite':card['is_favorite']})
            card.update(state='restoring',restore_stage=staged.name);write(card)
            rename_path(staged,directory)
            sync_directory(directory.parent)
            card.update(state='active',last_archive=card['archive'],archive=None);card.pop('restore_stage',None);write(card)
            source.unlink(missing_ok=True);owner.unlink(missing_ok=True)
            # All original maps are restored from saved bytes, never rerolled.
            from .manager import rebuild_index, invalidate_search_index
            rebuild_index();invalidate_search_index()
            return card
        except Exception:
            if staged.exists(): shutil.rmtree(staged)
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
        def text(y,value,size=26,fill='#edf1e5'):
            value=str(value)
            while draw.textlength(value,font=font(size))>700 and len(value)>1: value=value[:-2]+'…'
            draw.text((45,y),value,font=font(size),fill=fill)
        text(40,'CARTOVOX · WORLD COLLECTION',22,color)
        text(90,card.get('name','World'),38)
        text(148,card['edition'].upper()+' EDITION',26,color)
        thumb=safe_folder(folder/'thumbnail.png')
        if thumb.is_file():
            with Image.open(thumb) as art: image.paste(ImageOps.fit(art.convert('RGB'),(710,380)),(45,205))
        text(615,'Seed '+str(card.get('seed','—')),22)
        for i,trait in enumerate(card.get('traits',[])[:4]):
            text(665+i*48,trait['label']+': '+str(trait['value'])+trait['unit'])
        text(880,'Origin: '+card.get('origin','saved').title(),22)
        text(925,card['id'],18,color)
        text(970,'Local collectible · Geography stays reproducible',18)
        output=io.BytesIO();image.save(output,'PNG');return output.getvalue()


def discard_preview(identifier):
    with transaction():
        card=read(identifier)
        if card['state']!='active': raise ValueError('Only an unused preview can be discarded')
        if card.get('archive'):
            path=archive_file(card)
            card['archive']=None;write(card);path.unlink(missing_ok=True)
        return card


def rebind_inputs(directory,inputs):
    if not isinstance(inputs,list) or len(inputs)>128: raise ValueError('Invalid archived generation inputs')
    config=read_json(str(Path(directory)/'world_config.json'),{}) or {}
    for row in inputs:
        field=row.get('field','');relative=row.get('path','')
        if (field not in config or not re.fullmatch(r'[a-z_]+_path',field) or not relative.startswith('.collection-inputs/')
                or '..' in PurePosixPath(relative).parts or '\\' in relative or ':' in relative):
            raise ValueError('Invalid archived input path')
        path=safe_folder(Path(directory)/relative)
        if not path.is_file() or _digest(path)!=row.get('sha256'): raise ValueError('Archived input checksum mismatch')
        config[field]=relative
    if inputs: atomic_write_json(str(Path(directory)/'world_config.json'),config)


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
    marker=read_json(str(safe_folder(directory/MARKER)),{}) or {}
    return isinstance(marker,dict) and marker.get('id')==card['id']


def require_stage_owner(card,stage):
    safe_folder(stage)
    owner=safe_folder(stage.with_name(stage.name+'.owner'))
    if not owner.is_file() or owner.stat().st_size>4096:
        raise ValueError('Archive cleanup ownership could not be verified; files were kept')
    value=json.loads(owner.read_text())
    if (not card.get('cleanup_token') or value!={'card_id':card['id'],'token':card['cleanup_token']}):
        raise ValueError('Archive cleanup ownership could not be verified; files were kept')
