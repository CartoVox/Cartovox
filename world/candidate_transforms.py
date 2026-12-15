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
class Operation:
    id: str
    kind: str
    targets: tuple[str, ...]
    transform: Transform | None
    join: bool

    @classmethod
    def read(cls, raw):
        if not isinstance(raw, dict):
            raise ValueError("operation")
        kind = raw.get("kind")
        keys = {"id", "kind", "targets"}
        if kind in ("move", "duplicate"):
            keys.update(("pivot", "destination", "turn_udeg", "scale_ppm", "join"))
        elif kind != "delete":
            raise ValueError("kind")
        targets = raw.get("targets")
        if (raw.keys() - keys or not isinstance(targets, list) or not 1 <= len(targets) <= MAX_TARGETS
                or any(not isinstance(t, str) or not re.fullmatch("[0-9a-f]{32}", t) for t in targets)
                or len(set(targets)) != len(targets) or type(raw.get("join", False)) is not bool
                or not isinstance(raw.get("id"), str) or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", raw["id"])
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
