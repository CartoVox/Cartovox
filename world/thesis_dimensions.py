"""A local physical-size suffix for named-reference placement instructions."""
from __future__ import annotations

import re

from .brief_sizing import resolve
from .brief_units import convert, pattern as unit_pattern

NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'
# Keep invalid suffixes with their owning local request, including decimal dots.
SUFFIX=r'(?P<dimensions>\s+with\s+(?:radius|diameter|size)\b(?:(?!;|\n|[.!?](?=\s|$)).)*?)?'


def geometry(words,latitude,radius_km,default_radius):
    if not words: return {'shape':'circle','radius_km':default_radius}
    unit=unit_pattern('km')
    circle=re.fullmatch(rf'\s*with\s+(radius|diameter)\s+({NUMBER})\s*({unit})\s*',words,re.I)
    rectangle=re.fullmatch(rf'\s*with\s+size\s+({NUMBER})\s*({unit})?\s+by\s+({NUMBER})\s*({unit})\s*',words,re.I)
    if circle:
        request={'region':{'shape':'circle','lat':latitude},'measure':circle[1].lower(),
                 'distance':float(circle[2]),'unit':circle[3]}
    elif rectangle:
        request={'region':{'shape':'rect','lat':latitude},'unit':'km',
                 'height':convert(float(rectangle[1]),rectangle[2] or rectangle[4],'km'),
                 'width':convert(float(rectangle[3]),rectangle[4],'km')}
    else: raise ValueError('Use a supported distance unit and a valid radius, diameter or height-by-width size.')
    result=resolve(request,radius_km)
    return {'shape':result['shape'],**result['sizes']}
