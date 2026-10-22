"""A local physical-size suffix for named-reference placement instructions."""
from __future__ import annotations

import re

from .brief_sizing import resolve
from .brief_units import convert, pattern as unit_pattern

NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'
# Keep invalid suffixes with their owning local request, including decimal dots.
SURFACE=r'(?:rectangular\s+|rectangle\s+)?area\b(?:(?!;|\n|[.!?](?=\s|$)).)*?'
SUFFIX=rf'(?P<dimensions>\s+with\s+(?:radius|diameter|size|(?:rectangular\s+|rectangle\s+)?area)\b(?:(?!;|\n|[.!?](?=\s|$)).)*?)?'


def geometry(words,latitude,radius_km,default_radius):
    if not words: return {'shape':'circle','radius_km':default_radius}
    unit=unit_pattern('km')
    circle=re.fullmatch(rf'\s*with\s+(radius|diameter)\s+({NUMBER})\s*({unit})\s*',words,re.I)
    rectangle=re.fullmatch(rf'\s*with\s+size\s+({NUMBER})\s*({unit})?\s+by\s+({NUMBER})\s*({unit})\s*',words,re.I)
    surface=re.fullmatch(rf'\s*with\s+(?P<rect>rectangular\s+|rectangle\s+)?area\s+(?P<area>{NUMBER})\s*'
        rf'(?P<unit>{unit_pattern("km²")}|(?:%|percent)\s+of\s+(?:the\s+)?planet)'
        rf'(?:\s+at\s+ratio\s+(?P<wide>{NUMBER})\s*:\s*(?P<high>{NUMBER}))?\s*',words,re.I)
    if circle:
        request={'region':{'shape':'circle','lat':latitude},'measure':circle[1].lower(),
                 'distance':float(circle[2]),'unit':circle[3]}
    elif rectangle:
        request={'region':{'shape':'rect','lat':latitude},'unit':'km',
                 'height':convert(float(rectangle[1]),rectangle[2] or rectangle[4],'km'),
                 'width':convert(float(rectangle[3]),rectangle[4],'km')}
    elif surface:
        if surface['wide'] and (not surface['rect'] or float(surface['wide'])<=0 or float(surface['high'])<=0):
            raise ValueError('Use a positive width-to-height ratio with a rectangular area.')
        request={'region':{'shape':'rect' if surface['rect'] else 'circle','lat':latitude},'mode':'area',
                 'area':float(surface['area']),'area_unit':'planet_percent' if re.search(r'%|percent',surface['unit'],re.I) else surface['unit'],
                 'aspect_ratio':float(surface['wide'])/float(surface['high']) if surface['wide'] else 1}
    else: raise ValueError('Use supported units and a valid radius, diameter, height-by-width size or surface area.')
    result=resolve(request,radius_km)
    return {'shape':result['shape'],**result['sizes']}
