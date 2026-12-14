"""Seeded fictional cave layouts guided by saved rock, never underground surveys."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile
import time
import numpy as np
from . import lithology, map_documents, scene_projects
from .manifest import atomic_write_json, load_manifest
from .windows_safe import remove_tree, rename_path

MODEL = 1
CARBONATES = {'limestone', 'reef_limestone', 'dolostone', 'chalk', 'marble'}


class Changed(ValueError):
    """Saved source or proposed layout changed after review."""


def _encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def _integer(body,key,default,low,high):
    value=body.get(key,default)
    if type(value) is not int or not low<=value<=high:raise ValueError(f'{key} must be a whole number from {low} to {high}')
    return value


def _stamp(root):
    rows=[]
    for name in ('world.json','world_config.json','world_data.npz',lithology.OVERRIDE_FILE):
        path=root/name
        if path.is_symlink():raise ValueError('Cave sources must stay inside the saved world')
        if name == 'world.json':
            # First-time Library indexing atomically replaces this file while
            # Scene Studio opens. Only the collection pointer may be ignored.
            manifest = load_manifest(str(root)) or {}
            source = {k: v for k, v in manifest.items() if k != 'collection_card_id'}
            rows.append((name, hashlib.sha256(_encoded(source)).hexdigest()))
            continue
        info=path.stat() if path.exists() else None
        rows.append((name,info.st_size,info.st_mtime_ns,info.st_ino) if info else (name,None))
    return rows


def _source(world_dir,body):
    root=Path(world_dir);before=_stamp(root);manifest=load_manifest(str(root))
    if not manifest or not manifest.get('active_revision'):raise ValueError('Choose a committed world')
    lat,lon=body.get('lat'),body.get('lon')
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (lat,lon)) or not -90<=lat<=90 or not -180<=lon<=180:
        raise ValueError('Choose valid latitude and longitude on the saved world')
    with np.load(root/'world_data.npz',allow_pickle=False) as fields:
        land=fields['land']
        if land.ndim!=2 or not land.size:raise ValueError('The saved world grid is invalid')
        h,w=land.shape;r=min(h-1,max(0,int((90-lat)/180*h)));c=int(((lon+180)%360)/360*w)%w
        if not land[r,c]:raise ValueError('Choose a land cell for an underground scene')
        rock=lithology.cell_reading(str(root),r,c,fields)
    if _stamp(root)!=before:raise Changed('The world changed while reading its rock. Preview again.')
    key=rock.get('rock_key')
    if key not in CARBONATES and key!='basalt':raise ValueError('Choose limestone, another carbonate rock, or basalt. This generator does not infer a cave in other rock.')
    return dict(world_id=manifest['id'],world_created_at=manifest['created_at'],world_name=str(manifest.get('name') or '')[:120],revision=manifest['active_revision'],
                lat=lat,lon=(lon+180)%360-180,row=r,col=c,rock=rock['rock'],rock_key=key,
                rock_source=rock['rock_source'],stamp=before), 'karst' if key in CARBONATES else 'lava-tube'


def layout(kind,seed,rooms,ruins):
    from .floorplan.rock import cave
    return cave(kind, seed, rooms, ruins)


def preview(world_dir: str,body: dict) -> dict:
    source,kind=_source(world_dir,body)
    options=dict(seed=_integer(body,'seed',1,0,2147483647),rooms=_integer(body,'rooms',10,6,24),
                 size_m=_integer(body,'size_m',80,40,200),ruins=_integer(body,'ruins',0,0,6))
    name=body.get('name') or ('Karst cave' if kind=='karst' else 'Basalt lava tube')
    if not isinstance(name,str) or not name.strip() or len(name)>80 or any(ord(c)<32 for c in name):raise ValueError('Use a printable scene name of 1–80 characters')
    plan=layout(kind,options['seed'],options['rooms'],options['ruins'])
    settings=dict(base='full',resolution='2k',layers=list(scene_projects.LAYERS),appearance={
        'scene':dict(space='local',canvas='square',grid='square',columns=40,cell_size=options['size_m']/40,unit='m',background='#242329',color='#c5ae83',opacity=.15),
        'objects':plan['objects']})
    record=dict(format='cartovox-cave-source',version=MODEL,name=name.strip(),kind=kind,source=source,options=options,
                rooms=plan['rooms'],connections=plan['connections'],entrance=plan['entrance'])
    token=hashlib.sha256(_encoded(record)).hexdigest()
    return dict(token=token,record=record,settings=settings,svg=plan['svg'],
                note='Seeded fictional layout guided by a modelled rock candidate. It does not establish a real cave, its age, depth, groundwater or stability. Ruins and 3 m boundary walls are authoring choices; edit them in Scene Studio.')


def publish(world_dir: str,body: dict) -> dict:
    proposed=preview(world_dir,body)
    if body.get('token')!=proposed['token']:raise Changed('The source or cave options changed since preview. Review again.')
    request=body.get('request_id')
    if not isinstance(request,str) or not re.fullmatch('[0-9a-f]{32}',request):raise ValueError('A cave scene needs a valid request identity')
    identifier='scene_'+request
    from .scene_library_lock import library_lock
    with library_lock():
        root=scene_projects.root()
        existing=root/identifier
        if existing.exists():
            saved=scene_projects.metadata(scene_projects.resolve(identifier))
            if saved.get('cave_fingerprint')!=proposed['token']:raise Changed('This request already saved a different cave')
            return dict(scene=saved,url='/scene-studio.html?scene='+identifier,reused=True)
        if (root/'.trash'/identifier).exists():raise Changed('This cave scene is in trash; restore it from the library')
        scene_projects.require_capacity()
        staged=Path(tempfile.mkdtemp(prefix='.create-cave-',dir=root))
        try:
            source=proposed['record']['source']
            link=dict(world_id=source['world_id'],world_created_at=source['world_created_at'],
                      world_name=source['world_name'],world_revision=source['revision'])
            metadata=dict(format=scene_projects.FORMAT,version=1,id=identifier,name=proposed['record']['name'],
                          created_at=time.time(),cave_source=True,cave_fingerprint=proposed['token'],link=link,link_revision=1)
            atomic_write_json(str(staged/'scene.json'),metadata)
            atomic_write_json(str(staged/'cave-source.json'),proposed['record'])
            map_documents.save_document(staged,dict(id='composition',revision=0,name=metadata['name'],settings=proposed['settings']))
            if _stamp(Path(world_dir))!=source['stamp']:raise Changed('The world changed before the cave was saved; preview again')
            rename_path(staged, existing)
        finally:
            if staged.exists():remove_tree(staged)
    return dict(scene=metadata,url='/scene-studio.html?scene='+identifier,reused=False)


def read(folder):
    """Bounded inert provenance travels with a scene; never run it as a recipe."""
    path=Path(folder)/'cave-source.json'
    if not path.exists() and not path.is_symlink():return None
    if path.is_symlink() or path.stat().st_size>64*1024:raise ValueError('Invalid cave source')
    value=json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(value,dict) or value.get('format')!='cartovox-cave-source'
            or type(value.get('version')) is not int or value['version']!=MODEL
            or value.get('kind') not in ('karst','lava-tube')
            or not isinstance(value.get('source'),dict) or not isinstance(value.get('options'),dict)):
        raise ValueError('Unsupported cave source')
    _encoded(value)  # Strict UTF-8 text, never an executable or external resource.
    return value
