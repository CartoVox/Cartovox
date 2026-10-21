"""Reviewable feature placements relative to explicitly located author places."""
from __future__ import annotations

import hashlib
import math
import re

BEARINGS = {'north':0,'northeast':45,'east':90,'southeast':135,
            'south':180,'southwest':225,'west':270,'northwest':315}


def _name(value):
    return ' '.join(str(value or '').strip().strip('"“”\'').casefold().split())


def _point(row):
    if not isinstance(row,dict): return None
    point = row.get('homeland') or row
    try:
        lat,lon = float(point['lat']),float(point['lon'])
        if math.isfinite(lat) and math.isfinite(lon) and -90<=lat<=90 and -180<=lon<=180:
            return lat,lon
    except (KeyError,ValueError,TypeError,OverflowError):
        pass
    return None


def destination(point, bearing, distance, radius):
    lat,lon = map(math.radians,point); heading = math.radians(bearing)
    angle = distance / radius
    newlat = math.asin(max(-1,min(1,math.sin(lat)*math.cos(angle)+math.cos(lat)*math.sin(angle)*math.cos(heading))))
    newlon = lon+math.atan2(math.sin(heading)*math.sin(angle)*math.cos(lat),math.cos(angle)-math.sin(lat)*math.sin(newlat))
    return math.degrees(newlat), (math.degrees(newlon)+180)%360-180


def midpoint(first, second):
    vectors = [(math.cos(math.radians(lat))*math.cos(math.radians(lon)),
                math.cos(math.radians(lat))*math.sin(math.radians(lon)),math.sin(math.radians(lat))) for lat,lon in (first,second)]
    x,y,z = [sum(values) for values in zip(*vectors)]
    if math.sqrt(x*x+y*y+z*z)<1e-9: return None
    return math.degrees(math.atan2(z,math.hypot(x,y))), math.degrees(math.atan2(y,x))


def read_relations(text, feature_pattern, anchors, radii, radius_km):
    from .region_briefs import normalise_region, read_description, explain
    known = {}
    for row in anchors[:128] if isinstance(anchors,list) else []:
        point = _point(row)
        if point and _name(row.get('name')):
            known.setdefault(_name(row['name']),[]).append(point)
    # Quoted names can contain "and". Unquoted names must be an exact match.
    name = r'(?:"[^"\n]+"|“[^”\n]+”|[^,;.!?\n]+?)'
    pattern = re.compile(rf'\b(?:(?P<size>small|medium|large|vast)\s+)?(?P<feature>{feature_pattern})\b\s+'
        rf'(?:(?:in|to)\s+(?:the\s+)?)?(?:'
        rf'(?:(?P<distance>\d+(?:\.\d+)?)\s*km\s+)?(?P<direction>north[ -]?east|north[ -]?west|south[ -]?east|south[ -]?west|north|south|east|west)\s+of\s+(?P<anchor>{name})'
        rf'|near\s+(?P<near>{name})|between\s+(?P<first>{name})\s+and\s+(?P<second>{name}))(?=\s*(?:[,;.!?\n]|$))', re.I)
    proposals,leftovers,spans = [],[],[]
    for match in pattern.finditer(text):
        spans.append((match.start(),match.end()))
        evidence = match[0]
        before = text[max(0,match.start()-30):match.start()]
        if re.search(r'\b(?:no|not|without|avoid|maybe|perhaps)\s*$',before,re.I):
            leftovers.append({'text':evidence,'reason':'Negative or uncertain placement needs your choice.'});continue
        names = [match['anchor'] or match['near']] if not match['first'] else [match['first'],match['second']]
        points = [known.get(_name(name),[]) for name in names]
        if any(len(rows)!=1 for rows in points):
            leftovers.append({'text':evidence,'reason':'Name each anchor uniquely and give it a location in your geographic areas or realm roster.'});continue
        point = points[0][0]
        distance = float(match['distance'] or 1000)
        if not 1<=distance<=min(12000,math.pi*radius_km):
            leftovers.append({'text':evidence,'reason':'Use a distance from 1 to 12,000 km, within half the planet circumference.'});continue
        if match['first']:
            point = midpoint(point,points[1][0])
            if point is None:
                leftovers.append({'text':evidence,'reason':'Opposite points have no unique midpoint; place this area manually.'});continue
        elif match['direction']:
            point = destination(point,BEARINGS[re.sub(r'[ -]','',match['direction'].lower())],distance,radius_km)
        feature = match['feature'].lower()
        key = f'{feature}|{match["direction"] or "near" if not match["first"] else "between"}|{names}|{distance}'
        identity = hashlib.sha256(key.encode()).hexdigest()[:12]
        region = normalise_region({'id':f'edit_thesis_relative_{identity}', 'shape':'circle',
            'name':f'{feature.capitalize()} · {" / ".join(name.strip(chr(34)) for name in names)}',
            'text':feature,'lat':round(point[0],6),'lon':round(point[1],6),
            'radius_km':radii[match['size'] or 'medium']})
        proposals.append({'id':region['id'],'at':match.start(),'evidence':evidence,
            'feature':feature,'where':'relative','size':match['size'] or 'medium','region':region,
            'reading':explain(read_description(feature),region)+' Reviewed coordinates are fixed when applied; later anchor edits do not move this area.'})
    return proposals,leftovers,spans
