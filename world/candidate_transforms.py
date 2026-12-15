"""Spherical Shape transforms. Angles on the wire are integer microdegrees.

A "move" can change position, orientation, size or all three. Clockwise
turn follows parallel transport. Only the scale changes angular distance.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

import numpy as np

from .island_moves import rotation, unit

MICRO = 1_000_000
MAX_TARGETS = 128
MAX_HISTORY = 256


class Conflict(ValueError):
    """An ambiguous operation must be resolved before accepting this revision."""


def _int(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("range")
    return value


def _point(pair):
    if not isinstance(pair, list) or len(pair) != 2:
        raise ValueError("coordinate")
    lon = _int(pair[0], -180 * MICRO, 180 * MICRO - 1)
    lat = _int(pair[1], -90 * MICRO, 90 * MICRO)
    return lat / MICRO, lon / MICRO


@dataclass(frozen=True)
class Transform:
    pivot: np.ndarray
    destination: np.ndarray
    matrix: np.ndarray
    scale: float

    @classmethod
    def read(cls, raw):
        pivot = _point(raw["pivot"])
        destination = _point(raw.get("destination", raw["pivot"]))
        turn = _int(raw.get("turn_udeg", 0), -360 * MICRO, 360 * MICRO) / MICRO
        scale = _int(raw.get("scale_ppm", MICRO), 1, 100 * MICRO) / MICRO
        return cls(unit(*pivot), unit(*destination), rotation(pivot, destination, turn), scale)

    def apply(self, xyz, *, inverse=False, strict=True):
        """Map row vectors. Invalid inverse rays outside a shrunken cap miss."""
        if inverse:
            xyz = xyz @ self.matrix
        if self.scale != 1:
            cosine = np.clip(xyz @ self.pivot, -1., 1.)
            tangent = xyz - cosine[..., None] * self.pivot
            sine = np.linalg.norm(tangent, axis=-1)
            angle = np.arctan2(sine, cosine) * (1 / self.scale if inverse else self.scale)
            bad = (angle >= math.pi - 1e-12) | ((sine < 1e-12) & (cosine < 0))
            if strict and bad.any():
                raise Conflict("antipode")
            normal = tangent / np.maximum(sine[..., None], 1e-15)
            xyz = np.cos(angle)[..., None] * self.pivot + np.sin(angle)[..., None] * normal
            xyz = np.where(bad[..., None], np.nan, xyz)
        return xyz if inverse else xyz @ self.matrix.T


@dataclass(frozen=True)
class Brush:
    points: tuple[tuple[float, float], ...]
    radius_km: float
    height_m: int
    hardness: float
    detail_seed: int | None

    @classmethod
    def read(cls, raw):
        keys = {"id", "kind", "points", "radius_m", "height_m", "hardness_ppm", "detail_seed"}
        points = raw.get("points")
        if raw.keys() - keys or not isinstance(points, list) or not 1 <= len(points) <= 256:
            raise ValueError("brush")
        path = tuple(map(_point, points))
        vectors = np.array([unit(*point) for point in path])
        angles = np.arccos(np.clip((vectors[1:] * vectors[:-1]).sum(axis=1), -1, 1))
        if (angles >= math.pi - 1e-7).any() or angles.sum() > 2 * math.tau:
            raise ValueError("arc")
        limits = (1, 20000) if raw["kind"] == "add" else (-20000, -1)
        return cls(path, _int(raw.get("radius_m"), 1, 5000000) / 1000,
                   _int(raw.get("height_m"), *limits),
                   _int(raw.get("hardness_ppm", 500000), 0, MICRO) / MICRO,
                   _int(raw["detail_seed"], 0, 2**31 - 1) if "detail_seed" in raw else None)


@dataclass(frozen=True)
class Operation:
    id: str
    kind: str
    targets: tuple[str, ...]
    transform: Transform | None
    join: bool
    brush: Brush | None = None

    @classmethod
    def read(cls, raw):
        if not isinstance(raw, dict):
            raise ValueError("operation")
        if not isinstance(raw.get("id"), str) or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", raw["id"]):
            raise ValueError("operation")
        kind = raw.get("kind")
        if kind in ("add", "erase"):
            return cls(raw["id"], kind, (), None, True, Brush.read(raw))
        keys = {"id", "kind", "targets"}
        if kind in ("move", "duplicate"):
            keys.update(("pivot", "destination", "turn_udeg", "scale_ppm", "join"))
        elif kind != "delete":
            raise ValueError("kind")
        targets = raw.get("targets")
        if (raw.keys() - keys or not isinstance(targets, list) or not 1 <= len(targets) <= MAX_TARGETS
                or any(not isinstance(t, str) or not re.fullmatch("[0-9a-f]{32}", t) for t in targets)
                or len(set(targets)) != len(targets) or type(raw.get("join", False)) is not bool
                or (kind != "delete" and "pivot" not in raw)):
            raise ValueError("operation")
        return cls(raw["id"], kind, tuple(sorted(targets)),
                   None if kind == "delete" else Transform.read(raw), raw.get("join", False))


def operations(records):
    if not isinstance(records, list) or len(records) > MAX_HISTORY:
        raise ValueError("history")
    parsed = [Operation.read(record) for record in records]
    if len({op.id for op in parsed}) != len(parsed):
        raise ValueError("duplicate_id")
    return parsed
