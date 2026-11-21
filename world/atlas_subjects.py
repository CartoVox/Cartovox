"""Post-generation atlas subjects: every saved realm or an author's rectangle."""
import hashlib
import json
import math
import re
import numpy as np


def rectangle(raw):
    if not isinstance(raw,(list,tuple)) or len(raw)!=4 or any(type(x) not in (int,float) or not math.isfinite(x) for x in raw):
        raise ValueError('Atlas plate frame needs south, north, west and east coordinates')
    south,north,west,east=map(float,raw)
    if not -90<=south<north<=90 or not -180<=west<=180 or not -180<=east<=180 or west==east:
        raise ValueError('Atlas plate frame must have ordered latitudes and different longitudes within the world')
    if east<west:east+=360
    if north-south<.1 or east-west<.1:raise ValueError('Atlas plate frame must span at least 0.1 degrees')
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
        title_ref=f'realms:C{int(identifier)+1}',
        mode='region',region=_whole_window(grid,np.argwhere(land & (realm==identifier)),cfg.plate_region_km*.6),
        width_px=int(cfg.plate_width_region),subject={'realm':int(identifier)} if selection.get('region_outline') is not False else {},
        realm_subject=True,realm_id=int(identifier),why='Whole saved realm, including its islands') for identifier in identifiers]


def slot(plate):
    plate = subject_record(plate)
    name=str(plate.get('file') or '')
    # A plate the author added (world/atlas_plate_edits.py) is its own slot.
    unique = plate.get('custom_bounds') or plate.get('realm_subject') or plate.get('added_plate')
    return str(plate.get('kind')),name if unique else name[:2]


def subject_record(plate):
    """Recover identity markers omitted by the first deferred-record writer."""
    plate = dict(plate)
    stem = str(plate.get('source_file') or plate.get('file') or '')
    if plate.get('variant') == 'unlabelled':
        stem = stem.removesuffix('-unlabelled')
    realm = re.fullmatch(r'realm-(\d+)', stem)
    if realm:
        plate.update(realm_subject=True, realm_id=int(realm.group(1)))
    elif re.fullmatch(r'custom-[0-9a-f]{12}', stem):
        plate['custom_bounds'] = True
    elif re.fullmatch(r'50-[a-z0-9-]{0,80}-[0-9a-f]{6}', stem):
        plate['added_plate'] = True
    return plate


def regional_choice(selection):
    """Portable regional subjects, with framing only where it applies."""
    from .author_plates import FOLLOW, normalise_choice
    from .plates import region_framing_choice
    subject = selection.get('region_plates')
    if subject == 'rectangle':
        bounds = selection.get('region_bounds')
        rectangle(bounds)
        return dict(region_plates='rectangle', region_bounds=list(bounds),
                    region_title=selection.get('region_title') or 'Selected atlas region')
    if subject == 'realms':
        return dict(region_plates='realms',
                    **({'region_outline': False} if selection.get('region_outline') is False else {}))
    return {**({'region_plates': FOLLOW} if normalise_choice(subject) == FOLLOW else {}),
            **region_framing_choice(selection)}
