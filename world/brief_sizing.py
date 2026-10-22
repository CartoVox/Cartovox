"""Read-only area sizing on the configured sphere, shared by prose and UI."""
from __future__ import annotations

import math
from collections.abc import Mapping

from .brief_units import convert


def number(value,label,low,high):
    if (isinstance(value,bool) or not isinstance(value,(int,float))
            or not low<=value<=high or not math.isfinite(value)):
        raise ValueError(f'{label} must be a finite number from {low:g} to {high:g}.')
    return float(value)


def resolve(request,radius_km):
    if not isinstance(request,Mapping): raise ValueError('Sizing must be an object.')
    region=request.get('region')
    if not isinstance(region,Mapping) or region.get('shape') not in ('circle','rect'):
        raise ValueError('Size a circular or rectangular area; keep polygon outlines in the area tools.')
    radius=number(radius_km,'Planet radius',1,1000000)
    lat=number(region.get('lat',0),'Latitude',-90,90)
    mode=request.get('mode','set');shape=region['shape']
    if mode=='area':
        from .brief_surface_area import dimensions
        sizes=dimensions(request,shape,lat,radius)
    elif mode=='scale':
        scale=number(request.get('percent'),'Size percentage',10,1000)/100
        keys=['radius_km'] if shape=='circle' else ['lat_span_deg','lon_span_deg']
        sizes={key:number(region.get(key),'Current size',1e-12,1000000)*scale for key in keys}
    elif mode=='set':
        unit=str(request.get('unit','km'))
        distance=lambda key:convert(number(request.get(key),'Requested distance',1e-9,1000000000),unit,'km')
        if shape=='circle':
            measure=request.get('measure','radius')
            if measure not in ('radius','diameter'): raise ValueError('Choose radius or diameter.')
            sizes={'radius_km':distance('distance')/(2 if measure=='diameter' else 1)}
        else:
            parallel=math.cos(math.radians(lat))
            if abs(parallel)<1e-10: raise ValueError('At a pole, use the existing angular size controls.')
            sizes={'lat_span_deg':math.degrees(distance('height')/radius),
                   'lon_span_deg':math.degrees(distance('width')/(radius*parallel))}
    else: raise ValueError('Sizing mode must be set, scale or area.')
    bounds={'radius_km':(10,2500),'lat_span_deg':(.1,90),'lon_span_deg':(.1,180)}
    for key,value in sizes.items(): number(value,key.replace('_',' '),*bounds[key])
    if shape=='rect' and abs(lat)+sizes['lat_span_deg']/2>90+1e-9:
        raise ValueError('Height crosses a pole. Reduce the height or move the centre before sizing.')
    answer={'schema_version':1,'shape':shape,'sizes':sizes,'planet_radius_km':radius}
    if mode=='area':
        from .brief_surface_area import area_km2
        answer['surface_area_km2']=area_km2(shape,sizes,lat,radius)
        answer['planet_share_percent']=100*answer['surface_area_km2']/(4*math.pi*radius**2)
    return answer


def relocated_sizes(region,latitude,radius_km):
    """Keep a rectangle's meridian height and centre-parallel width when moved."""
    if not isinstance(region,Mapping) or region.get('shape')!='rect':
        raise ValueError('Preserving distance dimensions needs a rectangular area.')
    original=resolve({'region':region,'mode':'scale','percent':100},radius_km)['sizes']
    old_lat=number(region.get('lat'),'Current latitude',-90,90)
    new_lat=number(latitude,'New latitude',-90,90)
    old_parallel=math.cos(math.radians(old_lat));new_parallel=math.cos(math.radians(new_lat))
    if min(abs(old_parallel),abs(new_parallel))<1e-10:
        raise ValueError('At a pole, use the existing angular size controls.')
    moved={**region,**original,'lat':new_lat,
           'lon_span_deg':original['lon_span_deg']*old_parallel/new_parallel}
    return resolve({'region':moved,'mode':'scale','percent':100},radius_km)['sizes']
