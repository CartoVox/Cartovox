"""Post-generation atlas subjects: every saved realm or an author's rectangle."""
import hashlib
import json
import math
import numpy as np


def rectangle(raw):
    if not isinstance(raw,(list,tuple)) or len(raw)!=4 or any(type(x) not in (int,float) or not math.isfinite(x) for x in raw):
        raise ValueError('Atlas rectangle needs south, north, west and east coordinates')
    south,north,west,east=map(float,raw)
    if not -90<=south<north<=90 or not -180<=west<=180 or not -180<=east<=180 or west==east:
        raise ValueError('Atlas rectangle must have ordered latitudes and different longitudes within the world')
    if east<west:east+=360
    if north-south<.1 or east-west<.1:raise ValueError('Atlas rectangle must span at least 0.1 degrees')
    return [south,north,west,east]


def plan(inputs,selection):
    from .plates import _whole_window
    cfg,grid,land=inputs['cfg'],inputs['grid'],np.asarray(inputs['land'],bool)
    if selection.get('region_plates')=='rectangle':
        bounds=rectangle(selection.get('region_bounds'))
        title=str(selection.get('region_title') or 'Selected atlas region')[:120]
        key=hashlib.sha256(json.dumps([bounds,title]).encode()).hexdigest()[:12]
        return [dict(kind='region',file='custom-'+key,title=title,mode='region',region=bounds,
                     custom_bounds=True,width_px=int(cfg.plate_width_region),why='Rectangle selected by the author')]
    if selection.get('region_plates')!='realms':return None
    realm=getattr(inputs['settlement'],'realm',None)
    if realm is None or np.shape(realm)!=land.shape:raise ValueError('This saved world has no realm grid')
    identifiers=np.unique(np.asarray(realm)[land & (np.asarray(realm)>=0)])
    if len(identifiers)>256:raise ValueError('One atlas request supports up to 256 realm plates')
    if not len(identifiers):raise ValueError('This saved world has no realms to illustrate')
    names=(inputs.get('names') or {}).get('realms') or {}
    return [dict(kind='region',file=f'realm-{int(identifier)}',title=names.get(f'C{int(identifier)+1}') or f'Realm {int(identifier)+1}',
        mode='region',region=_whole_window(grid,np.argwhere(land & (realm==identifier)),cfg.plate_region_km*.6),
        width_px=int(cfg.plate_width_region),subject={'realm':int(identifier)} if selection.get('region_outline') is not False else {},
        realm_subject=True,realm_id=int(identifier),why='Whole saved realm, including its islands') for identifier in identifiers]


def slot(plate):
    name=str(plate.get('file') or '')
    return str(plate.get('kind')),name if plate.get('custom_bounds') or plate.get('realm_subject') else name[:2]
