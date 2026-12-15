"""Canonical material ids for validation and export. Only clients generate art."""
from functools import cache
import json
import math
import re

from .web_assets import WebAssets


def validate(row):
    if (not re.fullmatch(r'(ground|floor|wall|roof|water|paper|ink)\.[a-z][a-z-]*', row['id'])
            or row['id'].split('.')[0] != row['family'] or not row['label'] or not row['colours']['base']
            or not isinstance(row['tags'], list) or not math.isfinite(row['period_m']) or row['period_m'] <= 0):
        raise ValueError(row['id'])
    return row


@cache
def catalogue():
    entries = {}
    for row in json.loads(WebAssets.default().read('materials/catalogue.json')[0]):
        key = validate(row)['id']
        if key in entries:
            raise ValueError(key)
        entries[key] = row
    return entries


@cache
def aliases():
    names = {('city', 'ripples'): 'water.shallow#ripples', ('city', 'waterlines'): 'water.shallow#lines'}
    for key, row in catalogue().items():
        for source, name in row['legacy'].items():
            if (source, name) in names:
                raise ValueError(name)
            names[source, name] = key
        if row['family'] == 'roof':
            names['roof', key[5:]] = key
    return names


def resolve(identifier, source='city'):
    key = aliases().get((source, identifier), identifier)
    if key not in catalogue() and key not in ('water.shallow#ripples', 'water.shallow#lines'):
        raise ValueError(identifier)
    return key
