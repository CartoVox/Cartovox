"""Explicit coordinate/radius instructions become reviewed area proposals."""
from __future__ import annotations

import hashlib
import re

from .brief_units import convert, pattern as unit_pattern

NUMBER=r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'


def read_coordinates(text, feature_pattern, radii):
    from .region_briefs import normalise_region, read_description, explain
    from .thesis_places import negates_feature
    prefix=rf'\b(?:(?P<size>small|medium|large|vast)\s+)?(?P<feature>{feature_pattern})\b\s+at\s+'
    locations=(
        rf'(?P<lat>{NUMBER})\s*°?\s*(?P<ns>north|south|n|s)\s*(?:,\s*|\s+)(?P<lon>{NUMBER})\s*°?\s*(?P<ew>east|west|e|w)\b',
        rf'latitude\s+(?P<lat>{NUMBER})\s*(?:°|degrees?)?\s*,?\s*longitude\s+(?P<lon>{NUMBER})\s*(?:°|degrees?)?',
    )
    suffix=rf'(?:\s+(?:with\s+)?radius\s+(?P<radius>{NUMBER})\s*(?P<unit>{unit_pattern("km")}))?(?=\s*(?:[,;.!?\n]|$))'
    proposals,leftovers,spans=[],[],[]
    for location in locations:
        for match in re.finditer(prefix+location+suffix,text,re.I):
            spans.append(match.span())
            words=match.groupdict();lat,lon=float(words['lat']),float(words['lon'])
            before=text[max(0,match.start()-40):match.start()]
            reason=''
            if negates_feature(text,match.start()) or re.search(r'\b(?:maybe|perhaps|possibly|might|could)\s*$',before,re.I):
                reason='Negative or uncertain coordinates need your choice.'
            elif words.get('ns') and (lat<0 or lon<0):
                reason='Use unsigned numbers with N/S/E/W, or signed numbers with latitude and longitude.'
            elif not -90<=lat<=90 or not -180<=lon<=180:
                reason='Use latitude from -90 to 90 and longitude from -180 to 180 degrees.'
            if words.get('ns','').lower() in ('s','south'): lat=-lat
            if words.get('ew','').lower() in ('w','west'): lon=-lon
            radius=convert(float(words['radius']),words['unit'],'km') if words['radius'] else radii[words['size'] or 'medium']
            if not 10<=radius<=2500:
                reason='Use an area radius from 10 to 2,500 km, after unit conversion.'
            if reason:
                leftovers.append({'text':match[0],'reason':reason});continue
            feature=words['feature'].lower()
            identity=hashlib.sha256(f'{feature}|{lat:g}|{lon:g}|{radius:g}'.encode()).hexdigest()[:12]
            region=normalise_region(dict(id=f'edit_thesis_coordinate_{identity}',shape='circle',name=f'{feature.capitalize()} · {lat:g}°, {lon:g}°',
                text=feature,lat=lat,lon=lon,radius_km=radius))
            proposals.append(dict(id=region['id'],at=match.start(),evidence=match[0],feature=feature,where='coordinates',
                size=words['size'] or 'medium',region=region,reading=explain(read_description(feature),region)+' Review these explicit coordinates and radius before applying.'))
    # An unsupported local radius must not fall through as a planet radius.
    for location in locations:
        for match in re.finditer(prefix+location,text,re.I):
            if any(start<=match.start()<end for start,end in spans): continue
            tail=text[match.end():]
            if not re.match(r'\s+(?:with\s+)?radius\b',tail,re.I): continue
            boundary=re.search(r';|\n|[.!?](?=\s|$)',tail)
            end=match.end()+(boundary.start() if boundary else len(tail))
            spans.append((match.start(),end))
            leftovers.append({'text':text[match.start():end],
                'reason':'Use a supported distance unit and an area radius from 10 to 2,500 km.'})
    return sorted(proposals,key=lambda row:row['at']),leftovers,spans
