"""Turning a tripped threshold into a history event that can explain itself.

Every event a Living History run records carries:

* a **year** (and an end year for a war that runs on),
* a **type** from the Chronicle's own vocabulary (``world/historical_maps.py``
  ``EVENT_TYPES``: war, migration, border, settlement, route, disaster,
  politics) and a finer **kind** (annexation, secession, famine ...),
* its **cause chain** -- the measured pressures that tripped it, in the order
  they mattered, each with the number it was read from and where that number
  came from (a drought's rainfall against normal, a granary's reserve in
  years, a treasury in years of revenue, the road a conquest followed, the
  rain variability of the ground itself),
* its **geometry** in the shared ``{type, coordinates}`` vocabulary, so the
  Chronicle draws it, and the **parcels** whose owner it changed, so the
  political map at any year can be rebuilt from the log alone,
* the places it **ends** and the names it **changes**, which the Continuity
  Check reads to test a manuscript against what happened,
* any **pin** that forced or bent its outcome.

Names are composed by the world's own naming machinery (``world/names.py``
``Language``), in the tongue of the realm that gives them and with the
world's installed tongues, each from its own seeded stream so a name never
depends on what else was named first.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .historical_maps import EVENT_TYPES
# A year written into a sentence is marked as one, so every surface can write
# it in the world's calendar (world/history_years.py).
from .history_years import settle_event, written, year as dated, years as dated_span

#: The engine's kinds, the Chronicle type each is filed under, and how much
#: it matters (3 = always told; 1 = a cause other events point at).
KINDS: Dict[str, Tuple[str, int]] = {
    "annexation": ("border", 3),
    "conquest": ("war", 3),
    "war": ("war", 1),
    "revolt": ("war", 2),
    "secession": ("politics", 3),
    "collapse": ("politics", 3),
    "founding": ("politics", 3),
    "succession": ("politics", 1),
    "realm_end": ("politics", 3),
    "famine": ("disaster", 2),
    "lean_year": ("disaster", 1),
    "hunger": ("disaster", 1),
    "drought": ("disaster", 1),
    "hunger_averted": ("disaster", 1),
    "livelihood": ("settlement", 1),
    "advance": ("other", 1),
    "plague": ("disaster", 3),
    "migration": ("migration", 2),
    "settled": ("settlement", 1),
    "town_founded": ("settlement", 2),
    "town_grown": ("settlement", 2),
    "town_abandoned": ("settlement", 3),
    "road": ("route", 2),
    # Trade runs only (world/trade_empire.py).
    "first_trade": ("politics", 1),
    "reform": ("politics", 2),
    "great_work": ("settlement", 2),
    "raid": ("war", 1),
}
assert all(kind in EVENT_TYPES for kind, _ in KINDS.values())


def cause(label: str, value: str, source: str, events: Sequence[Optional[str]] = ()) -> Dict[str, Any]:
    """One reason an event happened. ``events`` are the ids of the earlier
    events the reason names (the famine, the lost war), kept so the
    Chronicle can link what led to what; a reason naming none has none."""
    row: Dict[str, Any] = {"label": label, "value": value, "source": source}
    cited = [str(item) for item in dict.fromkeys(events) if item]
    if cited:
        row["events"] = cited
    return row


def pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def years_of(value: float) -> str:
    value = max(0.0, float(value))
    return f"{value:.1f} year{'s' if abs(value - 1.0) > 0.05 else ''}"


def people(value: float) -> str:
    value = float(value)
    if value >= 1e6:
        return f"{value / 1e6:.1f} million"
    if value >= 1e3:
        return f"{value / 1e3:.0f} thousand"
    return f"{value:.0f}"


def drought_of(year: int) -> str:
    """"the drought of 309"; a year too small to read as one says so."""
    return f"the drought of {dated(year)}" if abs(int(year)) >= 100 else f"the drought of year {dated(year)}"


def km2(value: float) -> str:
    return f"{value:,.0f} km²"


def make_event(*, year: int, kind: str, title: str, subject: str, participants: Sequence[str] = (),
               realms: Sequence[str] = (), causes: Sequence[Mapping[str, str]] = (),
               consequence: str = "", geometry: Optional[Mapping[str, Any]] = None,
               parcels: Sequence[Sequence[Any]] = (), settlements: Sequence[str] = (),
               ends: Sequence[str] = (), renames: Sequence[Mapping[str, str]] = (),
               end_year: Optional[int] = None, pins: Sequence[Mapping[str, str]] = (),
               extra: Optional[Mapping[str, Any]] = None, prominence: Optional[int] = None) -> Dict[str, Any]:
    event_type, default = KINDS[kind]
    prominence = default if prominence is None else int(prominence)
    if ends or renames:
        # The Continuity Check reads endings and renamings from the Chronicle,
        # so an event that ends or renames a place is always told there.
        prominence = max(prominence, 2)
    event = {
        "id": f"y{year}-{kind}-{subject}",
        "year": int(year),
        "type": event_type,
        "kind": kind,
        "prominence": prominence,
        "title": title,
        "participants": list(dict.fromkeys(str(p) for p in participants if p)),
        "realms": list(dict.fromkeys(str(r) for r in realms if r)),
        "causes": [dict(row) for row in causes][:12],
        "consequence": consequence,
        "geometry": dict(geometry) if geometry else {"type": "point", "coordinates": []},
        "parcels": [list(row) for row in parcels],
        "settlements": list(settlements),
        "ends": [name for name in dict.fromkeys(ends) if name],
        "renames": [dict(row) for row in renames],
        "pins": [dict(row) for row in pins],
    }
    if end_year is not None and end_year > year:
        event["end_year"] = int(end_year)
    if extra:
        event.update(extra)
    return settle_event(event)


def describe(event: Mapping[str, Any]) -> str:
    """The event as a paragraph: its causes, then what came of it. Its years
    are marked (world/history_years.py), for the record that keeps it."""
    lines: List[str] = []
    causes = list(event.get("causes") or [])
    if causes:
        first, rest = causes[0], causes[1:]
        lines.append(f"Cause: {written(first, 'value')}")
        for row in rest:
            label = row.get("label") or ""
            if label in {"Route", "Geography", "Pin"}:
                lines.append(f"{label}: {written(row, 'value')}")
            else:
                lines.append(f"  {written(row, 'value')}")
    if event.get("consequence"):
        lines.append(f"Consequence: {written(event, 'consequence')}")
    lines.append("Generated by Living History from the world's own pressures.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def area_geometry(labels: np.ndarray, parcels: Iterable[int], max_points: int = 300) -> Dict[str, Any]:
    """The outline of some parcels as one area (the largest ring when they are apart)."""
    from .provinces import _simplify
    from .realm_shapes import _rings

    chosen = np.asarray(sorted(set(int(p) for p in parcels)), np.int64)
    if chosen.size == 0:
        return {"type": "point", "coordinates": []}
    mask = np.isin(labels, chosen)
    H, W = labels.shape
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return {"type": "point", "coordinates": []}
    r0, r1 = int(rows[0]), int(rows[-1]) + 1
    rings = _rings(mask[r0:r1])
    if not rings:
        return {"type": "point", "coordinates": []}
    ring = max(rings, key=len)
    points = [(float(y + r0), float(x)) for y, x in ring]
    tolerance = 0.4
    simple = _simplify(points + [points[0]], tolerance)[:-1]
    while len(simple) > max_points:
        tolerance *= 1.6
        simple = _simplify(points + [points[0]], tolerance)[:-1]
    if len(simple) < 3:
        return {"type": "point", "coordinates": []}
    coords = [[round(-180.0 + x * 360.0 / W, 3), round(90.0 - y * 180.0 / H, 3)] for y, x in simple]
    return {"type": "area", "coordinates": coords}


def point_geometry(lon: float, lat: float) -> Dict[str, Any]:
    return {"type": "point", "coordinates": [round(float(lon), 3), round(float(lat), 3)]}


def line_geometry(points: Sequence[Tuple[float, float]]) -> Dict[str, Any]:
    coords = []
    for lon, lat in points:
        pair = [round(float(lon), 3), round(float(lat), 3)]
        if not coords or coords[-1] != pair:
            coords.append(pair)
    if len(coords) < 2:
        return point_geometry(*points[0]) if points else {"type": "point", "coordinates": []}
    # A line crossing the seam is split by the drawing code; keep it whole here.
    return {"type": "line", "coordinates": coords[:400]}


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

class HistoryNamer:
    """New realm and town names in the world's own tongues.

    Each name has its own seeded stream (``sha256((seed, key))`` as everywhere
    else in naming), so the name a secession takes does not change because a
    town was founded earlier in the run. Names already in the world are not
    reused."""

    def __init__(self, seed: int, taken: Iterable[str] = ()) -> None:
        self.seed = int(seed)
        self.taken = {str(name).casefold() for name in taken if name}
        self._languages: Dict[str, Any] = {}

    def _language(self, family: Optional[str]):
        from .names import Language, _stable_hash, family_order, family_specs
        specs = family_specs()
        key = family if family in specs else (family_order() or list(specs))[0]
        if key not in self._languages:
            self._languages[key] = Language(key, self.seed + 4000 + _stable_hash(("living-history", key)) % 997)
        return self._languages[key]

    def _rng(self, key: str):
        from .names import _stable_hash
        return np.random.default_rng(_stable_hash((self.seed, f"living-history/name/{key}")) % (2 ** 31))

    def _fresh(self, make, key: str, fallback: str) -> str:
        rng = self._rng(key)
        for _ in range(12):
            try:
                name = str(make(rng)).strip()
            except Exception:  # noqa: BLE001 - a name is flavour, never a failure
                break
            if name and name.casefold() not in self.taken:
                self.taken.add(name.casefold())
                return name
        name = fallback
        suffix = 2
        while name.casefold() in self.taken:
            name = f"{fallback} {suffix}"
            suffix += 1
        self.taken.add(name.casefold())
        return name

    def realm(self, family: Optional[str], key: str, seat: str = "") -> str:
        language = self._language(family)

        def make(rng):
            if seat and float(rng.random()) < 0.45:
                gens = language.generic.get("realm") or ()
                if gens:
                    return f"{gens[int(rng.integers(0, len(gens)))]} of {seat}"
                return seat
            return language.draft(rng, "realm")[0]
        return self._fresh(make, f"realm/{key}", f"Realm of {seat or 'the New Lands'}")

    def town(self, family: Optional[str], key: str) -> str:
        language = self._language(family)
        return self._fresh(lambda rng: language.draft(rng, "city")[0], f"town/{key}", "Newtown")

    def plague(self, family: Optional[str], key: str, place: str) -> str:
        rng = self._rng(f"plague/{key}")
        words = ("Pestilence", "Fever", "Sweating Sickness", "Wasting", "Great Mortality", "Red Cough")
        return f"the {words[int(rng.integers(0, len(words)))]} of {place}"


def distance_text(km: float) -> str:
    return f"{km:,.0f} km"


def frontier_text(count: int) -> str:
    return f"{count} province{'s' if count != 1 else ''}"


def share_text(value: float) -> str:
    if value < 0.001:
        return "under 0.1%"
    return f"{value * 100:.1f}%"


def safe_ratio(a: float, b: float) -> float:
    return float(a) / float(b) if b and math.isfinite(b) and b > 0 else 0.0
