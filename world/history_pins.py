"""The author's pins: facts a Living History run must respect on every run.

A history run decides wars, famines and borders from the world's pressures,
which means that run on run it can take away something the author's book
depends on. A pin is the author saying "this holds, whatever the dice say":

* ``realm_endures`` -- the realm never falls: it is never annexed, never
  collapses and never ends (it can still lose a frontier province);
* ``never_annexed_by`` -- the realm is never annexed by one named realm, and
  that realm never takes its capital;
* ``border_holds`` -- no ground changes hands between two realms, from one
  year to another (or for the whole run);
* ``realm_ends`` -- the realm ends in a given year (and not before);
* ``realm_founded`` -- a new realm, with the author's name, is founded at a
  settlement in a given year;
* ``settlement_endures`` -- the settlement is never abandoned or sacked.

The engine treats each as a hard constraint and reports, pin by pin, whether
it held on its own, held because the pin forced an outcome ("held by your
pin", with the events it changed), or could not hold and why.

Pins are the author's own data, kept in ``history_pins.json`` beside the
world (and copied into every revision); a run never writes them. The same
file keeps the history-run events the author deleted from the Chronicle, so a
second run does not put them back.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .history_years import year as dated
from .manifest import atomic_write_json, read_json

PINS_FILE = "history_pins.json"
SCHEMA_VERSION = 1
MAX_PINS = 200
MAX_DISMISSED = 4000
YEAR_LIMIT = 1_000_000

KINDS: Dict[str, Dict[str, Any]] = {
    "realm_endures": {"label": "A realm never falls", "needs": ("realm",)},
    "never_annexed_by": {"label": "A realm is never annexed by another", "needs": ("realm", "other")},
    "border_holds": {"label": "A border holds", "needs": ("realm", "other")},
    "realm_ends": {"label": "A realm ends in a given year", "needs": ("realm", "year")},
    "realm_founded": {"label": "A realm is founded in a given year", "needs": ("name", "settlement", "year")},
    "settlement_endures": {"label": "A settlement endures", "needs": ("settlement",)},
}


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _year(value: Any) -> Optional[int]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        raise ValueError(f"{value!r} is not a year") from None
    if abs(number) > YEAR_LIMIT:
        raise ValueError(f"Year {number} is out of range")
    return number


def normalise_pin(value: Mapping[str, Any], *, realms: Optional[Iterable[str]] = None,
                  settlements: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """One pin, validated; raises ValueError naming what is wrong.

    ``realms`` and ``settlements`` are the ids the world knows; when given, a
    pin naming any other is refused rather than saved to fail later."""
    if not isinstance(value, Mapping):
        raise ValueError("A pin is an object")
    kind = str(value.get("kind") or "")
    if kind not in KINDS:
        raise ValueError(f"Unknown pin kind {kind!r}")
    pin: Dict[str, Any] = {
        "id": _text(value.get("id"), 60) or f"pin_{uuid.uuid4().hex[:10]}",
        "kind": kind,
        "realm": _text(value.get("realm"), 80) or None,
        "other": _text(value.get("other"), 80) or None,
        "settlement": _text(value.get("settlement"), 40) or None,
        "name": _text(value.get("name"), 120) or None,
        "year": _year(value.get("year")),
        "from_year": _year(value.get("from_year")),
        "to_year": _year(value.get("to_year")),
        "note": _text(value.get("note"), 500),
        "created_at": int(value.get("created_at") or time.time()),
    }
    for need in KINDS[kind]["needs"]:
        if pin.get(need) in (None, ""):
            raise ValueError(f"{KINDS[kind]['label']}: {need.replace('_', ' ')} is required")
    if pin["realm"] and pin["other"] and pin["realm"] == pin["other"]:
        raise ValueError("A pin between two realms needs two different realms")
    if pin["from_year"] is not None and pin["to_year"] is not None and pin["to_year"] < pin["from_year"]:
        raise ValueError("A border cannot hold until a year before it starts holding")
    known_realms = set(realms) if realms is not None else None
    for key in ("realm", "other"):
        if known_realms is not None and pin[key] and pin[key] not in known_realms:
            raise ValueError(f"No realm {pin[key]!r} in this world")
    if settlements is not None and pin["settlement"] and pin["settlement"] not in set(settlements):
        raise ValueError(f"No settlement {pin['settlement']!r} in this world")
    return pin


def load_pins(world_dir: str) -> Dict[str, Any]:
    raw = read_json(os.path.join(world_dir, PINS_FILE), {}) or {}
    pins: List[Dict[str, Any]] = []
    skipped = 0
    for row in (raw.get("pins") or [])[:MAX_PINS] if isinstance(raw, Mapping) else []:
        try:
            pins.append(normalise_pin(row))
        except ValueError:
            skipped += 1
    dismissed = sorted({str(item)[:160] for item in (raw.get("dismissed") or [])
                        if isinstance(item, str)})[:MAX_DISMISSED] if isinstance(raw, Mapping) else []
    return {"schema_version": SCHEMA_VERSION, "pins": pins, "dismissed": dismissed, "skipped_records": skipped}


def save_pins(world_dir: str, pins: Iterable[Mapping[str, Any]], *,
              dismissed: Optional[Iterable[str]] = None,
              realms: Optional[Iterable[str]] = None,
              settlements: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    rows = [normalise_pin(row, realms=realms, settlements=settlements) for row in pins]
    if len(rows) > MAX_PINS:
        raise ValueError(f"A world keeps at most {MAX_PINS} history pins")
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("Two pins share one id")
    current = load_pins(world_dir)
    kept = sorted({str(item)[:160] for item in (dismissed if dismissed is not None else current["dismissed"])})
    atomic_write_json(os.path.join(world_dir, PINS_FILE), {
        "schema_version": SCHEMA_VERSION, "pins": rows, "dismissed": kept[:MAX_DISMISSED]})
    return load_pins(world_dir)


def pins_digest(pins: Iterable[Mapping[str, Any]]) -> str:
    """What the run depends on in the pins (not their notes or timestamps)."""
    keys = ("kind", "realm", "other", "settlement", "name", "year", "from_year", "to_year")
    rows = sorted(json.dumps({key: row.get(key) for key in keys}, sort_keys=True) for row in pins)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()[:16]


def _said(value: Any) -> str:
    return dated(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def describe(pin: Mapping[str, Any], realm_names: Mapping[str, str],
             settlement_names: Mapping[str, str]) -> str:
    """The pin as the author would say it, its years marked
    (world/history_years.py): a caller that shows or keeps it settles them."""
    realm = realm_names.get(str(pin.get("realm")), str(pin.get("realm") or "the realm"))
    other = realm_names.get(str(pin.get("other")), str(pin.get("other") or "the other realm"))
    place = settlement_names.get(str(pin.get("settlement")), str(pin.get("settlement") or "the settlement"))
    kind = pin.get("kind")
    if kind == "realm_endures":
        return f"{realm} never falls"
    if kind == "never_annexed_by":
        return f"{realm} is never annexed by {other}"
    if kind == "border_holds":
        span = ""
        if pin.get("from_year") is not None and pin.get("to_year") is not None:
            span = f" from year {dated(pin['from_year'])} to year {dated(pin['to_year'])}"
        elif pin.get("from_year") is not None:
            span = f" from year {dated(pin['from_year'])}"
        elif pin.get("to_year") is not None:
            span = f" until year {dated(pin['to_year'])}"
        return f"The border between {realm} and {other} holds{span}"
    if kind == "realm_ends":
        return f"{realm} ends in year {_said(pin.get('year'))}"
    if kind == "realm_founded":
        return f"{pin.get('name')} is founded at {place} in year {_said(pin.get('year'))}"
    if kind == "settlement_endures":
        return f"{place} endures"
    return str(kind)
