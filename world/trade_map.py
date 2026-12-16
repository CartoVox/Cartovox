"""Reduce the geometry graph onto political parcels, retaining native course checks."""
from __future__ import annotations

import copy
import math

import numpy as np

from . import trade_geometry as tg
from .geometry_cache import GeometryCache
from .history_engine import Stopped

CACHE = GeometryCache(max_bytes=128 << 20)


def graph_for(geo, scope, sites):
    # Large homogeneous blocks still split at coasts, borders, voids and faces.
    block = 1
    while math.ceil(geo.h/block)*math.ceil(geo.w/block) > 16384:
        block *= 2
    return tg.build_trade_graph(geo, dict(scope, block=block, sites=sites), cache=CACHE)


def contacts(g, graph):
    """Count real contacts, including the second periodic axis and polar joins."""
    h, w = g.shape
    geo = graph.geometry
    labels = {}
    for node in graph.nodes:
        if node.kind == "land":
            labels[node.id] = int(g.labels[min(h-1, int((node.row+.5)*h/geo.h)),
                                           min(w-1, int((node.col+.5)*w/geo.w))])
    edges = {}
    for edge in graph.edges:
        if edge.kind == "land":
            a, b = sorted((labels[edge.a], labels[edge.b]))
            if a >= 0 and a != b:
                edges[a, b] = edges.get((a, b), 0)+edge.contact
    return edges


class CourseMap:
    """Pack one bit per native cell per mask while sampling. A hundred
    courses must not inflate the same deflated member a hundred times.
    """
    def __init__(self, geo):
        self.geo = copy.copy(geo)
        self.geo.bands = self.bands
        self.bits = {}

    def keep(self, key, lo, hi, field):
        if key not in self.bits:
            self.bits[key] = np.empty((self.geo.h, (self.geo.w+7)//8), np.uint8)
        self.bits[key][lo:hi] = np.packbits(field.astype(bool, copy=False), axis=1)

    def at(self, key, r, c):
        if key not in self.bits:
            return np.zeros(np.broadcast(r, c).shape, bool)
        return (self.bits[key][r, c//8] & (128 >> (c % 8))) != 0

    def bands(self, names, rows, cols, block_rows):
        x = np.arange(*cols)[None, :] % self.geo.w
        for lo in range(*rows, block_rows):
            hi = min(rows[1], lo+block_rows)
            y = np.arange(lo, hi)[:, None]
            yield lo, hi, {key: self.at(key, y, x) for key in names}

    def verified(self, path, mode):
        return tg.verify_course(self.geo, None, path, mode=mode).ok


def sample(geo, wanted, rr, cc, stop):
    from .field_blocks import open_world
    reader = getattr(geo, "reader", None)
    source = reader or open_world(geo.world_dir)
    members = source.members
    if reader:
        names = {k for k, v in members.items() if v.shape == (geo.h, geo.w)}
    else:
        from .continent_generation import stored_fields
        # The parent sampler returns -1 for a layer on a different grid.
        # Do not present that sentinel as four seasons of observed rain.
        parent = {k for k, v in members.items() if v.shape == source.grid}
        names = parent | (geo.source.available() if geo.kind == "region" else set(stored_fields()))
    keys = sorted((names & wanted) | set(geo.field_names("realm")))
    native = CourseMap(geo)
    arrays = {}
    batch = 4 if reader else len(keys)
    rows = max(1, min(256, (8 << 20)//(geo.w*batch*4)))
    for offset in range(0, len(keys), batch):
        for lo, hi, fields in geo.bands(keys[offset:offset+batch], (0, geo.h), (0, geo.w), rows):
            if stop and stop():
                raise Stopped("Trade survey cancelled")
            take = np.where((rr >= lo) & (rr < hi))
            for key, field in fields.items():
                if key not in arrays:
                    arrays[key] = np.empty(rr.shape, field.dtype)
                arrays[key][take] = field[rr[take]-lo, cc[take]]
                if key in ("land", "lake", "flat_inside"):
                    native.keep(key, lo, hi, field)
    if not {"land", "realm"} <= arrays.keys():
        raise ValueError("Trade needs saved realms")
    excluded = geo.excluded(rr, cc, arrays) | geo.other_face(rr, cc)
    arrays["land"][excluded] = False
    return arrays, native
