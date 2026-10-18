"""Seeded geosite selection, spherical spacing and record assembly."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from world.geosite_ground import _Ground
from world.geosite_specs import KIND_FAMILY


def _pick(ground: _Ground, score: np.ndarray, eligible: np.ndarray, count: int,
          spacing_km: float, rng: np.random.Generator,
          taken: Optional[List[np.ndarray]] = None, taken_km: float = 0.0) -> List[Tuple[int, int, float]]:
    """The best-scoring eligible cells, at least ``spacing_km`` apart, with a
    little seeded jitter so ties do not line up on the grid."""
    if count <= 0 or not eligible.any():
        return []
    flat = np.flatnonzero(eligible.reshape(-1))
    s = score.reshape(-1)[flat]
    jitter = 0.85 + 0.3 * rng.random(flat.size)
    order = flat[np.argsort(-(s * jitter), kind="stable")][:20000]
    xyz = ground.grid.xyz.reshape(-1, 3)
    min_dot = math.cos(spacing_km / ground.radius_km)
    taken_dot = math.cos(taken_km / ground.radius_km) if taken_km > 0 else 2.0
    held = np.zeros((0, 3))
    others = np.asarray(taken, dtype=float).reshape(-1, 3) if taken else np.zeros((0, 3))
    out = []
    for index in order:
        v = xyz[index]
        if held.shape[0] and float(np.max(held @ v)) > min_dot:
            continue
        if others.shape[0] and float(np.max(others @ v)) > taken_dot:
            continue
        held = np.vstack([held, v])
        r, c = divmod(int(index), ground.cols)
        out.append((r, c, float(score[r, c])))
        if len(out) >= count:
            break
    return out


def _unitv(lat: float, lon: float) -> np.ndarray:
    a, b = math.radians(lat), math.radians(lon)
    return np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])


def _record(ground: _Ground, kind: str, r: int, c: int, **extra: Any) -> Dict[str, Any]:
    lat, lon = ground.latlon(r, c)
    row = {"kind": kind, "family": KIND_FAMILY[kind], "row": int(r), "col": int(c),
           "lat": round(lat, 4), "lon": round(lon, 4),
           "elevation_m": int(round(float(ground.elevation[r, c])))}
    row.update(extra)
    return row


def _rank_status(rows: List[Dict[str, Any]], activity: Sequence[float],
                 rng: np.random.Generator, shares=(0.35, 0.3)) -> None:
    """Active, dormant and extinct by rank of activity within one setting, so
    every arc world has some of each and the busiest boundaries hold the live
    ones; ground with almost no activity left is extinct whatever its rank."""
    if not rows:
        return
    keyed = sorted(range(len(rows)), key=lambda k: -(activity[k] * (0.9 + 0.2 * rng.random())))
    n = len(rows)
    for rank, k in enumerate(keyed):
        if activity[k] < 0.12:
            status = "extinct"
        elif rank < round(shares[0] * n):
            status = "active"
        elif rank < round((shares[0] + shares[1]) * n):
            status = "dormant"
        else:
            status = "extinct"
        rows[k]["status"] = status


#: The least distance between two coastal landforms of one kind: the grid
#: can split one inlet or one barrier coast into pieces, and a map that names
#: each piece names the same place three times.
_SPACING_KM = {"fjord": 140.0, "sound": 260.0, "lagoon": 340.0, "barrier": 320.0,
               "cay": 300.0, "atoll": 120.0, "ria": 220.0, "estuary": 220.0,
               "headland": 350.0, "sea_cliffs": 450.0, "isthmus": 500.0, "island_arc": 900.0,
               "spit": 300.0, "barrier_reef": 600.0, "fringing_reef": 600.0}


def _thin(g: _Ground, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    kept: List[Dict[str, Any]] = []
    held: Dict[str, List[np.ndarray]] = {}
    for row in rows:
        v = _unitv(row["lat"], row["lon"])
        limit = math.cos(_SPACING_KM.get(row["kind"], 0.0) / g.radius_km)
        others = held.setdefault(row["kind"], [])
        if others and float(np.max(np.asarray(others) @ v)) > limit:
            continue
        others.append(v)
        kept.append(row)
    return kept
