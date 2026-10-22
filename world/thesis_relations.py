"""Reviewable feature placements relative to explicitly located author places."""
from __future__ import annotations

import hashlib
import math
import re

from .brief_placement import destination, midpoint, interpolate
from .brief_units import convert, pattern as unit_pattern
from .thesis_dimensions import SUFFIX, geometry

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


def read_relations(text, feature_pattern, anchors, radii, radius_km):
    from .region_briefs import normalise_region, read_description, explain
    from .thesis_places import negates_feature
    known = {}
    for row in anchors[:128] if isinstance(anchors,list) else []:
        point = _point(row)
        if point and _name(row.get('name')):
            known.setdefault(_name(row['name']),[]).append(point)
    # Quoted names can contain "and". Unquoted names must be an exact match.
    name = r'(?:"[^"\n]+"|“[^”\n]+”|[^,;.!?\n]+?)'
    pattern = re.compile(rf'\b(?:(?P<size>small|medium|large|vast)\s+)?(?P<feature>{feature_pattern})\b\s+'
        rf'(?:(?:in|to)\s+(?:the\s+)?)?(?:'
        rf'(?:(?P<distance>\d+(?:\.\d+)?)\s*(?P<unit>{unit_pattern("km")})\s+)?(?P<direction>north[ -]?east|north[ -]?west|south[ -]?east|south[ -]?west|north|south|east|west)\s+of\s+(?P<anchor>{name})'
        rf'|(?P<bearing_distance>\d+(?:\.\d+)?)\s*(?P<bearing_unit>{unit_pattern("km")})\s+(?:on\s+)?bearing\s+(?P<bearing>\d+(?:\.\d+)?)\s*(?:°|degrees?)\s+from\s+(?P<bearing_anchor>{name})'
        rf'|(?P<percent>\d+(?:\.\d+)?)\s*(?:%|percent)\s+(?:of\s+the\s+way\s+)?from\s+(?P<route_first>{name})\s+to\s+(?P<route_second>{name})'
        rf'|near\s+(?P<near>{name})|at\s+(?!(?:[+-]?(?:\d|\.\d)|latitude\b))(?P<at>{name})'
        rf'|between\s+(?P<first>{name})\s+and\s+(?P<second>{name})){SUFFIX}(?=\s*(?:[,;!?\n]|\.(?!\d)|$))', re.I)
    proposals,leftovers,spans = [],[],[]
    for match in pattern.finditer(text):
        spans.append((match.start(),match.end()))
        evidence = match[0]
        before = text[max(0,match.start()-30):match.start()]
        if negates_feature(text,match.start()) or re.search(r'\b(?:maybe|perhaps|possibly|might|could)\s*$',before,re.I):
            leftovers.append({'text':evidence,'reason':'Negative or uncertain placement needs your choice.'});continue
        pair=match['first'] or match['route_first']
        names = [match['anchor'] or match['near'] or match['at'] or match['bearing_anchor']] if not pair else [pair,match['second'] or match['route_second']]
        points = [known.get(_name(name),[]) for name in names]
        if any(len(rows)!=1 for rows in points):
            leftovers.append({'text':evidence,'reason':'Name each anchor uniquely and give it a location in your geographic areas or realm roster.'});continue
        point = points[0][0]
        distance = convert(float(match['distance'] or match['bearing_distance'] or 1000),
                           match['unit'] or match['bearing_unit'] or 'km','km')
        if not match['route_first'] and not match['at'] and not 1<=distance<=min(12000,math.pi*radius_km):
            leftovers.append({'text':evidence,'reason':'Use a distance from 1 to 12,000 km, within half the planet circumference.'});continue
        if pair:
            fraction=float(match['percent'])/100 if match['percent'] else .5
            if not 0<=fraction<=1:
                leftovers.append({'text':evidence,'reason':'A position along the route needs 0 to 100 percent.'});continue
            point = interpolate(point,points[1][0],fraction) if match['route_first'] else midpoint(point,points[1][0])
            if point is None:
                leftovers.append({'text':evidence,'reason':'Opposite points have no unique midpoint; place this area manually.'});continue
        elif match['direction']:
            point = destination(point,BEARINGS[re.sub(r'[ -]','',match['direction'].lower())],distance,radius_km)
        elif match['bearing']:
            bearing=float(match['bearing'])
            if not 0<=bearing<=360:
                leftovers.append({'text':evidence,'reason':'Use a bearing from 0 to 360 degrees clockwise from north.'});continue
            point=destination(point,bearing,distance,radius_km)
        feature = match['feature'].lower()
        key = f'{feature}|{match["direction"] or "near" if not pair else "between"}|{names}|{distance}'
        if match['bearing']: key+=f'|bearing:{match["bearing"]}'
        if match['percent']: key+=f'|fraction:{match["percent"]}'
        if match['at']: key+='|at'
        try:
            dimensions=geometry(match['dimensions'],round(point[0],6),radius_km,radii[match['size'] or 'medium'])
        except (TypeError,ValueError,OverflowError) as error:
            leftovers.append({'text':evidence,'reason':str(error)});continue
        if match['dimensions']: key+='|dimensions:'+' '.join(match['dimensions'].casefold().split())
        identity = hashlib.sha256(key.encode()).hexdigest()[:12]
        region = normalise_region({'id':f'edit_thesis_relative_{identity}', **dimensions,
            'name':f'{feature.capitalize()} · {" / ".join(name.strip(chr(34)) for name in names)}',
            'text':feature,'lat':round(point[0],6),'lon':round(point[1],6)})
        proposals.append({'id':region['id'],'at':match.start(),'evidence':evidence,
            'feature':feature,'where':'relative','size':match['size'] or 'medium','region':region,
            'reading':explain(read_description(feature),region)+' Reviewed coordinates are fixed when applied; later anchor edits do not move this area.'})
    return proposals,leftovers,spans
