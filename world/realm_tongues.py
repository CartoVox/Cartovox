"""The languages a built world's nations speak, as the author sets them.

A tester: "Is there currently a means of editing which languages a country
speaks? I haven't been able to find it." There was one, on the realm roster
in Create, for realms the author placed before the world was built; a nation
the world grew, or any nation once the world existed, spoke whatever its
founding hearth's ground gave it.

This module is that choice for any nation of a saved world. It is saved as
a lore edit keyed by the realm's id (``lore_overrides.json`` ``realm_tongues``,
``{"C3": {"family": "tongue:valoric", "also": "khorash", "share": "region"}}``)
and read only by the names, so applying it is a rebuild that starts at the
names: the terrain, climate, rivers, borders and towns stay exactly as they
are, and the nation's place names are drawn again in its language.

* ``family`` is what the nation speaks: its own name, its capital, its
  people, and every place inside its borders.
* ``also`` is a second language spoken in one part of it, and ``share`` how
  much (:data:`SHARES`). The part is the nation's ground nearest to where
  that language is otherwise spoken (a neighbour's speech carried over the
  border), or, when nobody else speaks it, the ground farthest from the
  capital (a province of its own). It is one connected stretch, so the map
  reads as two peoples, not as a coin toss per town.

Names the author chose are theirs and stay; only generated names move.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Mapping, Optional

#: How much of a nation speaks its second language: share of its ground.
SHARES = {"corner": 0.15, "region": 0.3, "half": 0.5}
DEFAULT_SHARE = "region"

#: As the panel says each share.
SHARE_LABELS = {"corner": "A corner of it", "region": "A region of it", "half": "Half of it"}

REALM_KEY = re.compile(r"C(\d+)")

#: The kinds of name a nation's language never reaches: a continent is
#: named by everyone who lives on it, the sea by every shore.
SHARED_KINDS = frozenset({"continent", "sea", "world"})


def clean(spec: Any, known: Optional[set] = None) -> Optional[Dict[str, Any]]:
    """One nation's language choice, normalised; None when it chooses nothing.

    ``known`` is the families the world can name in (``family_order()`` with
    its tongues installed); a family outside it raises ``ValueError``, so a
    typo is refused rather than saved as a language no name can be drawn in.
    """
    if spec is None:
        return None
    if isinstance(spec, str):
        spec = {"family": spec}
    if not isinstance(spec, Mapping):
        raise ValueError("A nation's language is a family, and optionally a second one")
    family = str(spec.get("family") or "").strip()
    if not family:
        return None
    also = str(spec.get("also") or "").strip() or None
    if known is not None:
        for value in (family, also):
            if value and value not in known:
                raise ValueError(f"Not a language of this world: {value}")
    if also == family:
        also = None
    out: Dict[str, Any] = {"family": family}
    if also:
        share = str(spec.get("share") or DEFAULT_SHARE)
        if share not in SHARES:
            raise ValueError("A second language is spoken in a corner, a region or half of the nation")
        out.update(also=also, share=share)
    return out


def clean_all(rows: Any, known: Optional[set] = None, *, strict: bool = False) -> Dict[str, Dict[str, Any]]:
    """Every nation's choice by realm key (``C<n>``), sorted; bad rows are
    dropped, or refused when ``strict``."""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(rows, Mapping):
        return out
    for key in sorted(rows, key=lambda value: (len(str(value)), str(value))):
        if not REALM_KEY.fullmatch(str(key)):
            if strict:
                raise ValueError(f"Not a nation of this world: {key}")
            continue
        try:
            spec = clean(rows[key], known)
        except ValueError:
            if strict:
                raise
            continue
        if spec:
            out[str(key)] = spec
    return out


def owner_of(key: str) -> Optional[int]:
    """The realm map's value for a realm key (``C3`` is 2)."""
    match = REALM_KEY.fullmatch(str(key or ""))
    return int(match.group(1)) - 1 if match else None


def choice(spec: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """What an applied record asked for, without where it landed (``zone``)."""
    if not isinstance(spec, Mapping) or not spec.get("family"):
        return None
    return {key: spec[key] for key in ("family", "also", "share") if spec.get(key)}


def applied(names: Optional[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The nation languages a world's names were drawn with, by realm key."""
    intent = (names or {}).get("language_intent") or {}
    rows = intent.get("realm_tongues") if isinstance(intent, Mapping) else None
    return {str(key): dict(value) for key, value in (rows or {}).items()
            if isinstance(value, Mapping) and value.get("family")}


def zone_family(spec: Optional[Mapping[str, Any]], lat: float, lon: float,
                radius_km: float) -> Optional[str]:
    """The family spoken at a point of a nation with an applied ``spec``:
    its second language inside the zone the names drew it in, else its own."""
    if not isinstance(spec, Mapping) or not spec.get("family"):
        return None
    zone = spec.get("zone")
    if spec.get("also") and isinstance(zone, Mapping):
        try:
            km = great_circle_km(float(zone["lat"]), float(zone["lon"]), float(lat), float(lon),
                                 float(radius_km))
            if km <= float(zone["km"]):
                return str(spec["also"])
        except (KeyError, TypeError, ValueError):
            pass
    return str(spec["family"])


def frame_latlon(frame: Any, row: int, col: int) -> tuple:
    """A frame cell's latitude and longitude, whichever shape the frame
    keeps them in (one value per row and column, or one per cell)."""
    import numpy as np
    lat = np.asarray(frame.lat_deg, dtype=float)
    lon = np.asarray(frame.lon_deg, dtype=float)
    return (float(lat[row] if lat.ndim == 1 else lat[row, col]),
            float(lon[col] if lon.ndim == 1 else lon[row, col]))


def great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float, radius_km: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    cosine = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return math.acos(max(-1.0, min(1.0, cosine))) * radius_km


def changed(before: Optional[Mapping[str, Any]], after: Mapping[str, Mapping[str, Any]]) -> set:
    """The realm keys whose language choice differs between a world's last
    names and the choices the rebuild draws with."""
    old = {key: choice(value) for key, value in applied(before).items()}
    new = {key: choice(value) for key, value in (after or {}).items()}
    return {key for key in set(old) | set(new) if old.get(key) != new.get(key)}
