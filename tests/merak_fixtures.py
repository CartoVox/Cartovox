"""Synthetic Merak exporter-shaped data; no vendor artwork or user map."""
import base64
import json
import struct

import numpy as np


def encoded(samples, mode='D'):
    values = np.asarray(samples).ravel()
    if mode == 'W':
        raw = values.astype(np.uint8).tobytes()
    elif mode == 'h':
        raw = np.rint(values * 32).astype('<u2').tobytes()
    else:
        words = np.rint(values * 32).astype(np.int64) if mode in ('D', 'H') else values.astype(np.int64)
        if mode == 'D':
            words = (np.diff(words, prepend=0) + 32768) & 65535
        raw = bytearray()
        start = 0
        while start < len(words):
            end = start + 1
            while end < len(words) and end - start < 255 and words[end] == words[start]:
                end += 1
            raw.extend(struct.pack('<BB' if mode == 'R' else '<BH', end - start, int(words[start])))
            start = end
    return mode + base64.b64encode(raw).decode()


def map_document(mode='D', projection='equirect', blobs=True):
    heights = np.full((64, 128), 30., dtype=np.float32)
    heights[8:54, 28:104] = 130
    doc = {'meta': {'name': 'Merak fixture coast', 'custom': True},
           'terrainProj': projection,
           'terrain': {'w': 128, 'h': 64, 'height': encoded(heights, mode)},
           'cities': {'a': {'name': 'Fixture Harbour', 'x': 0, 'y': 0, 'capital': True}},
           'labels': {'a': {'text': 'Fixture Hills', 'x': 20, 'y': 10}},
           'factions': {'a': {'name': 'Fixture Kingdom', 'color': '#aa7733'}},
           'territories': {'a': {'factionId': 'a', 'points': [[-35,-15], [35,-15], [35,35], [-35,35]]}},
           'waterways': {'a': {'branches': [{'pts': [[10,25], [4,5], [-30,-20]]}]}},
           'routes': {'a': {'kind': 'road', 'pts': [[0,0], [15,8]]}},
           'lore': {'a': {'title': 'Original lore', 'body': 'Reported as omitted'}},
           'units': {'a': {'name': 'Not a CartoVox unit'}}}
    value = {'app': 'merak', 'version': 2, 'doc': doc}
    if blobs:
        value['blobs'] = {'height': doc['terrain']['height']}
        doc['terrain']['height'] = {'$blob': 'height'}
    return value, heights


def map_bytes(**kwargs):
    return json.dumps(map_document(**kwargs)[0]).encode()
