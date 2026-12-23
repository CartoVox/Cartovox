"""Provinces: every realm's land divided among the towns that govern it.

A realm with the ground and the towns for it is split into provinces, each
seated at one of its towns -- the capital's always among them -- and grown
from the seats by travel cost, the way the realms themselves were grown, so a
provincial border falls on a ridge or a great river rather than a straight
line. Each province is named for its seat in the realm's own word for one
("County of Tholazoth", "Kurahara Province"); a realm uses one word for all of
its provinces.

The division is geography, so it is written beside the world rather than into
its generated lore: ``provinces.json`` (every province, and the borders
between provinces of one realm as lines) and ``provinces.npz`` (which province
each cell is in). The lore carries the rows with the author's edits applied --
``lore_overrides.provinces`` holds a size and, by province id, a name and a
description -- so the Compendium, the dossiers and the map all say the same thing.
A province's id is its seat's (``province_t23``), so a name an author gave it
holds for as long as that town is still a seat.
"""
from __future__ import annotations

import copy
import heapq
import math
import os
import zlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: 2 records every realm's settlements beside its provinces (world/regiments.py).
SCHEMA_VERSION = 2
FILE = "provinces.json"
RASTER = "provinces.npz"

#: How much ground a province covers (a multiple of TARGET_KM2), and how
#: many of the realm's settlements it holds on average, at each size.
SIZES = {"fewer": (2.2, 4), "balanced": (1.0, 3), "more": (0.45, 2)}
SIZE_LABELS = {"fewer": "Fewer, larger provinces", "balanced": "Balanced",
               "more": "More, smaller provinces"}
TARGET_KM2 = 100_000.0
MAX_PER_REALM = 24
#: The flood runs on at most this many cells; a larger world is coarsened.
MAX_NODES = 300_000
#: A river draining this much is a border worth keeping.
RIVER_KM2 = 100_000.0
RIVER_PENALTY = 0.8      # in cells of travel, for crossing onto such a river
#: A capital's province reaches further than a regional centre's, and that
#: further than a town's.
SEAT_WEIGHT = (0.8, 0.9, 1.0)
NAME_LIMIT = 120
DESCRIPTION_LIMIT = 2000
MAX_EDITS = 2000
LEVEL_NAME_LIMIT = 40


def clean_level_names(value: Any) -> Dict[str, str]:
    """Optional words for the country/realm and four nested divisions."""
    if not isinstance(value, Mapping):
        return {}
    out = {}
    for level in range(5):
        word = value.get(str(level), value.get(level))
        if not isinstance(word, str):
            continue
        word = " ".join(word.replace("{", "").replace("}", "").split())[:LEVEL_NAME_LIMIT]
        if word:
            out[str(level)] = word
    return out


def hierarchy_names(overrides: Any) -> Dict[str, Any]:
    value = overrides if isinstance(overrides, Mapping) else {}
    names = clean_level_names(value.get("level_names"))
    own = value.get("realm_level_names")
    realms = {str(key): cleaned for key, words in list(own.items())[:512]
              if str(key) and (cleaned := clean_level_names(words))} if isinstance(own, Mapping) else {}
    return {**({"level_names": names} if names else {}),
            **({"realm_level_names": realms} if realms else {})}


def term_for(overrides: Any, realm_id: str, level: int, fallback: str) -> str:
    value = overrides if isinstance(overrides, Mapping) else {}
    own = value.get("realm_level_names")
    own = own.get(str(realm_id)) if isinstance(own, Mapping) else None
    word = (clean_level_names(own).get(str(level))
            or clean_level_names(value.get("level_names")).get(str(level)))
    return f"{word} of {{}}" if word else fallback


def custom_terms(rows: Sequence[Mapping[str, Any]]) -> bool:
    return any(row.get("generated_term") and row.get("term") != row["generated_term"] for row in rows)


def level_label(rows: Sequence[Mapping[str, Any]]) -> str:
    from .divisions import _level_words
    return _level_words(list(rows)) if custom_terms(rows) else "Provinces"

#: A realm's word for a province, by language family (or a tongue's
#: dominant flavour). ``{}`` is the seat's name.
TERMS: Dict[str, Tuple[str, ...]] = {
    "default": ("Province of {}", "County of {}", "March of {}"),
    "vahlen": ("{} Shire", "Hundred of {}", "{} March"),
    "aeloria": ("Duchy of {}", "County of {}", "Vale of {}"),
    "qadir": ("Wilayat of {}", "Emirate of {}", "Province of {}"),
    "shen": ("{} Province", "Prefecture of {}", "{} Domain"),
    "motu": ("{} District", "Lands of {}", "{} Reach"),
    "khorash": ("Hold of {}", "Barony of {}", "Fastness of {}"),
    "french": ("Comté of {}", "Duchy of {}", "Province of {}"),
    "russian": ("Oblast of {}", "Governorate of {}", "Volost of {}"),
    "latin": ("Provincia {}", "Province of {}", "Diocese of {}"),
    "old_english": ("{} Shire", "Earldom of {}", "Hundred of {}"),
    "spanish": ("Province of {}", "Marquesado of {}", "County of {}"),
    "cherokee": ("{} District", "Lands of {}", "Towns of {}"),
    "greek": ("Nome of {}", "Theme of {}", "Satrapy of {}"),
    "norse": ("{} Fylke", "Jarldom of {}", "Hundred of {}"),
    "arabic": ("Wilayat of {}", "Emirate of {}", "Province of {}"),
    "japanese": ("{} Province", "{} Domain", "Prefecture of {}"),
}

_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


# ---------------------------------------------------------------------------
# The author's part
# ---------------------------------------------------------------------------

def clean_overrides(value: Any) -> Dict[str, Any]:
    """An author's provinces: a size, and names and descriptions by id."""
    value = value if isinstance(value, Mapping) else {}
    size = value.get("size") if value.get("size") in SIZES else "balanced"
    edits: Dict[str, Dict[str, str]] = {}
    for key, edit in list((value.get("edits") or {}).items())[:MAX_EDITS]:
        if not isinstance(edit, Mapping):
            continue
        name = " ".join(str(edit.get("name") or "").split())[:NAME_LIMIT]
        description = str(edit.get("description") or "").strip()[:DESCRIPTION_LIMIT]
        if name or description:
            edits[str(key)] = {key_: text for key_, text in (("name", name), ("description", description)) if text}
    return {"size": size, "edits": edits, **hierarchy_names(value)}


def name_for(term: Any, seat: str) -> str:
    return str(term or "Province of {}").replace("{}", str(seat))


def apply(lore: Dict[str, Any], overrides: Any, names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Give the lore's provinces their final names, in place, and return them.

    Runs once every rename is settled: a province the author has not named
    takes its seat's current name, and one they have keeps theirs.
    """
    edits = clean_overrides(overrides)["edits"]
    cities = (names or {}).get("cities") or {}
    realm_names = {str(row.get("id")): str(row.get("name") or "") for row in lore.get("realms") or []
                   if isinstance(row, Mapping)}
    rows = [row for row in lore.get("provinces") or [] if isinstance(row, dict) and row.get("id")]
    for row in rows:
        seat = str(cities.get(row.get("seat_id")) or row.get("seat") or row.get("seat_id") or "")
        row["seat"] = seat
        row["generated_term"] = row.get("generated_term") or row.get("term") or "Province of {}"
        row["term"] = term_for(overrides, str(row.get("realm_id")), 1, row["generated_term"])
        row["generated_name"] = name_for(row.get("term"), seat)
        edit = edits.get(row["id"]) or {}
        # A province brought in with the author's own map keeps the name it
        # had there until they rename it here.
        row["name"] = edit.get("name") or row.get("imported_name") or row["generated_name"]
        row["description"] = edit.get("description") or ""
        row["authored"] = bool(edit) or bool(row.get("imported_name"))
        row["realm_name"] = realm_names.get(str(row.get("realm_id")), "")
    lore["provinces"] = rows
    return rows


def of_realm(lore: Mapping[str, Any], realm_id: str) -> List[Mapping[str, Any]]:
    return [row for row in lore.get("provinces") or []
            if isinstance(row, Mapping) and str(row.get("realm_id")) == str(realm_id)]


def of_settlement(lore: Mapping[str, Any], settlement_id: str) -> Optional[Mapping[str, Any]]:
    for row in lore.get("provinces") or []:
        if isinstance(row, Mapping) and settlement_id in (row.get("settlements") or []):
            return row
    return None


# ---------------------------------------------------------------------------
# Who may be a seat
# ---------------------------------------------------------------------------

def settlements(summary: Mapping[str, Any], names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Every settlement the summary saved, with its gazetteer id and tier."""
    names = names if names is not None else (summary.get("names") or {})
    city_names = names.get("cities") or {}
    out = []
    for prefix, tier, key in (("C", 0, "cradles"), ("s", 1, "secondary_centres"), ("t", 2, "towns")):
        for index, row in enumerate(summary.get(key) or [], 1):
            if not isinstance(row, Mapping):
                continue
            try:
                r, c = int(row["row"]), int(row["col"])
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            fid = f"{prefix}{index}"
            out.append({"id": fid, "tier": tier, "name": str(city_names.get(fid) or row.get("name") or fid),
                        "row": r, "col": c, "lat": lat, "lon": lon,
                        "score": float(row.get("suitability") or 0.0)})
    return out


def capitals(lore: Mapping[str, Any], summary: Mapping[str, Any],
             names: Optional[Mapping[str, Any]] = None) -> Dict[str, str]:
    """Every realm capital's settlement id -> its realm's id.

    A realm's capital is the lore's: the settlement of that name among the
    realm's own (``realm_settlements``), as its regiments and its market read
    it. Only the first realms sit in a founding hearth (a C id); the rest are
    seated in a regional centre or a town, so a reader that takes the C tier
    for "capital" called most capitals ordinary towns.
    """
    from .nations import capital_moves
    moves = capital_moves(names if names is not None else (summary.get("names") or {}))
    places = {row["id"]: row for row in settlements(summary, names)}
    members = lore.get("realm_settlements") or {}
    out: Dict[str, str] = {}
    moved = _realm_rows(lore) if moves else {}
    for key, place in moves.items():
        row = moved.get(int(key[1:]) - 1) or {}
        out[place] = str(row.get("id") or f"realm_{key[1:]}")
    moved_realms = set(out.values())
    for realm in lore.get("realms") or []:
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        realm_id = str(realm["id"])
        if realm_id in moved_realms:
            continue
        held = [str(item.get("id") if isinstance(item, Mapping) else item)
                for item in members.get(realm_id) or []]
        # A world that never listed its realms' towns (an import) is read by
        # the capital's name alone.
        held = held or list(places)
        name = str(realm.get("capital") or "").casefold()
        named = [key for key in held if key in places and places[key]["name"].casefold() == name]
        if not named:
            # A capital renamed since the members were listed: the capital
            # province's seat is the same town under its id.
            seat = next((str(row.get("seat_id")) for row in of_realm(lore, realm_id) if row.get("capital")), None)
            named = [seat] if seat in places else []
        if named:
            out[min(named, key=lambda key: (places[key]["tier"], key))] = realm_id
    return out


def _realm_rows(lore: Mapping[str, Any]) -> Dict[int, Dict[str, Any]]:
    """The realm map's value ``v`` → its lore realm (key C{v+1})."""
    out: Dict[int, Dict[str, Any]] = {}
    for realm in lore.get("realms") or []:
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        owner = (realm.get("provenance") or {}).get("realm_owner_id")
        if not isinstance(owner, int) or isinstance(owner, bool):
            number = str(realm["id"]).rsplit("_", 1)[-1]
            owner = int(number) - 1 if number.isdigit() else None
        if isinstance(owner, int) and owner >= 0 and owner not in out:
            out[owner] = dict(realm)
    return out


def _gc_km(a: Mapping[str, float], b: Mapping[str, float], radius_km: float, sheet=None) -> float:
    if sheet is not None:
        # A flat world's sheet: straight km (world/planar_grid.py Sheet).
        return sheet.km(a["lat"], a["lon"], b["lat"], b["lon"])
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    dlon = math.radians(b["lon"] - a["lon"])
    cos = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(dlon)
    return radius_km * math.acos(max(-1.0, min(1.0, cos)))


def _capital(cands: Sequence[Dict[str, Any]], realm: Mapping[str, Any], radius_km: float, sheet=None):
    seat = (realm.get("provenance") or {}).get("seat") or {}
    try:
        point = {"lat": float(seat["lat"]), "lon": float(seat["lon"])}
    except (KeyError, TypeError, ValueError):
        point = None
    if point is not None:
        return min(cands, key=lambda row: (_gc_km(row, point, radius_km, sheet), row["tier"], row["id"]))
    capital = str(realm.get("capital") or "").casefold()
    named = [row for row in cands if row["name"].casefold() == capital]
    return named[0] if named else cands[0]


def _choose_seats(cands: List[Dict[str, Any]], want: int, spacing_km: float, radius_km: float,
                  coarse, sheet=None) -> List[Dict[str, Any]]:
    """The capital, then the greatest towns that are not crowding one another."""
    chosen: List[Dict[str, Any]] = []
    taken = set()
    for factor in (1.0, 0.6, 0.35, 0.0):
        for row in cands:
            if len(chosen) >= want:
                break
            cell = coarse(row)
            if row in chosen or cell in taken:
                continue
            if all(_gc_km(row, other, radius_km, sheet) >= spacing_km * factor for other in chosen):
                chosen.append(row)
                taken.add(cell)
        if len(chosen) >= want:
            break
    order = {row["id"]: index for index, row in enumerate(cands)}
    return sorted(chosen, key=lambda row: order[row["id"]])


# ---------------------------------------------------------------------------
# The division
# ---------------------------------------------------------------------------

def _coarsening(ruled: int, width: int) -> int:
    k = max(1, math.ceil(math.sqrt(ruled / MAX_NODES)))
    while width % k:
        k += 1
    return k


def _flood(mask: np.ndarray, seats: List[Dict[str, Any]], elevation: np.ndarray, drainage: np.ndarray,
           k: int, radius_km: float, sheet=None) -> np.ndarray:
    """Which seat governs each cell of one realm: -1 outside it. On a flat
    world's ``sheet`` every cell is the same size and its east and west
    edges meet only on a torus."""
    h, w = mask.shape
    rows = np.flatnonzero(mask.any(axis=1))
    r0 = (int(rows[0]) // k) * k
    r1 = min(h, -(-(int(rows[-1]) + 1) // k) * k)
    sub = mask[r0:r1]
    pad = (-sub.shape[0]) % k
    elev = np.where(sub, elevation[r0:r1], 0.0)
    drain = np.where(sub, drainage[r0:r1], 0.0)
    if pad:
        sub = np.vstack([sub, np.zeros((pad, w), bool)])
        elev = np.vstack([elev, np.zeros((pad, w))])
        drain = np.vstack([drain, np.zeros((pad, w))])
    H, W = sub.shape[0] // k, w // k

    def blocks(values):
        return values.reshape(H, k, W, k)

    count = blocks(sub).sum(axis=(1, 3))
    ok = count > 0
    mean_elev = blocks(elev).sum(axis=(1, 3)) / np.maximum(count, 1)
    river = blocks(drain).max(axis=(1, 3)) >= RIVER_KM2
    mult = 1.0 + 2.0 * np.clip((mean_elev - 900.0) / 1800.0, 0.0, 1.5)
    lat = 90.0 - (r0 + (np.arange(H) + 0.5) * k) * 180.0 / h
    if sheet is None:
        dy = math.pi * radius_km / h * k
        dx = np.maximum(2.0 * math.pi * radius_km / w * k * np.cos(np.radians(lat)), 0.05 * dy)
    else:
        dy = sheet.dy_km(h) * k
        dx = np.full(H, sheet.dx_km(w) * k)
    wraps = sheet is None or sheet.wraps

    ok_l, mult_l, river_l, dx_l = ok.ravel().tolist(), mult.ravel().tolist(), river.ravel().tolist(), dx.tolist()
    n = H * W
    weights = [SEAT_WEIGHT[min(int(seat["tier"]), 2)] for seat in seats]
    first: Dict[int, int] = {}
    for index, seat in enumerate(seats):
        f = ((seat["row"] - r0) // k) * W + seat["col"] // k
        if 0 <= f < n and ok_l[f]:
            first.setdefault(int(f), index)
    river_step = RIVER_PENALTY * dy
    from .flood_kernel import nearest_seed
    labels = nearest_seed(ok, mult, list(first), list(first.values()), dy=dy, dx=dx,
                          moves=_NEIGHBOURS, wraps=wraps, river=river, river_step=river_step,
                          weights=weights)
    dist = [math.inf] * n
    owner = [-1] * n
    heap: List[Tuple[float, int, int]] = []
    if labels is None:
        for f, index in first.items():
            dist[f], owner[f] = 0.0, index
            heap.append((0.0, f, index))
        heapq.heapify(heap)
    while heap:
        d, f, s = heapq.heappop(heap)
        if d > dist[f] or owner[f] != s:
            continue
        i, j = divmod(f, W)
        weight = weights[s]
        for di, dj in _NEIGHBOURS:
            ni = i + di
            if ni < 0 or ni >= H:
                continue
            nj = j + dj
            if not wraps and (nj < 0 or nj >= W):
                continue
            g = ni * W + nj % W
            if not ok_l[g]:
                continue
            step = math.hypot(dj * 0.5 * (dx_l[i] + dx_l[ni]), di * dy) * mult_l[g] * weight
            if river_l[g] and not river_l[f]:
                step += river_step
            nd = d + step
            if nd < dist[g]:
                dist[g], owner[g] = nd, s
                heapq.heappush(heap, (nd, g, s))
    if labels is None:
        labels = np.asarray(owner, dtype=np.int32).reshape(H, W)
    # Ground the flood cannot walk to (an island of the realm) goes to the
    # nearest seat as the crow flies.
    stray = ok & (labels < 0)
    if stray.any() and sheet is not None:
        si, sj = np.nonzero(stray)
        near = np.stack([np.atleast_1d(sheet.km(lat[si], -180.0 + (sj + 0.5) * k * 360.0 / w,
                                                seat["lat"], seat["lon"])) for seat in seats])
        labels[si, sj] = np.argmin(near, axis=0).astype(np.int32)
    elif stray.any():
        si, sj = np.nonzero(stray)
        slat = np.radians(lat[si])
        slon = np.radians(-180.0 + (sj + 0.5) * k * 360.0 / w)
        best = np.full(si.shape, np.inf)
        pick = np.zeros(si.shape, np.int32)
        for index, seat in enumerate(seats):
            la, lo = math.radians(seat["lat"]), math.radians(seat["lon"])
            cos = np.sin(slat) * math.sin(la) + np.cos(slat) * math.cos(la) * np.cos(slon - lo)
            angle = np.arccos(np.clip(cos, -1.0, 1.0))
            nearer = angle < best
            best[nearer], pick[nearer] = angle[nearer], index
        labels[si, sj] = pick
    fine = np.repeat(np.repeat(labels, k, axis=0), k, axis=1)[:r1 - r0]
    out = np.full(mask.shape, -1, np.int32)
    out[r0:r1] = np.where(mask[r0:r1], fine, -1)
    return out


def _terms_for(family: Optional[str], specs: Mapping[str, Mapping[str, Any]]) -> Tuple[str, ...]:
    if family in TERMS:
        return TERMS[str(family)]
    spec = specs.get(str(family)) or {}
    if spec.get("sounds"):
        return TERMS["default"]       # a tongue in its own letters keeps plain scaffolding
    flavours = (spec.get("tongue") or {}).get("flavours") or {}
    if flavours:
        dominant = sorted(flavours.items(), key=lambda kv: (-float(kv[1]), kv[0]))[0][0]
        return TERMS.get(dominant, TERMS["default"])
    return TERMS["default"]


def _label_point(rr: np.ndarray, cc: np.ndarray, h: int, w: int, sheet=None) -> Dict[str, float]:
    if sheet is not None:
        # The middle of a flat world's province is the mean of its cells
        # (the nearest way round on a torus), not of points on a sphere.
        r = float(rr.mean())
        if sheet.wraps:
            angle = cc * (2.0 * math.pi / w)
            c = (math.atan2(np.sin(angle).mean(), np.cos(angle).mean()) % (2.0 * math.pi)) * w / (2.0 * math.pi)
        else:
            c = float(cc.mean())
        dc = np.abs(cc - c)
        if sheet.wraps:
            dc = np.minimum(dc, w - dc)
        nearest = int(np.argmin((rr - r) ** 2 + dc ** 2))
        r, c = int(rr[nearest]), int(cc[nearest])
        return {"lat": round(90.0 - (r + 0.5) * 180.0 / h, 4),
                "lon": round(-180.0 + (c + 0.5) * 360.0 / w, 4)}
    lat = np.radians(90.0 - (rr + 0.5) * 180.0 / h)
    lon = np.radians(-180.0 + (cc + 0.5) * 360.0 / w)
    x, y, z = (np.cos(lat) * np.cos(lon)).mean(), (np.cos(lat) * np.sin(lon)).mean(), np.sin(lat).mean()
    mlat = math.degrees(math.atan2(z, math.hypot(x, y)))
    mlon = math.degrees(math.atan2(y, x))
    r = min(h - 1, max(0, int((90.0 - mlat) / 180.0 * h)))
    c = min(w - 1, max(0, int((mlon + 180.0) / 360.0 * w)))
    # The mean of a crescent lies outside it; the nearest of its own cells
    # to that mean is where the name goes.
    dc = np.abs(cc - c)
    dc = np.minimum(dc, w - dc)
    nearest = int(np.argmin((rr - r) ** 2 + dc ** 2))
    r, c = int(rr[nearest]), int(cc[nearest])
    return {"lat": round(90.0 - (r + 0.5) * 180.0 / h, 4), "lon": round(-180.0 + (c + 0.5) * 360.0 / w, 4)}


def divide(realm: np.ndarray, elevation: np.ndarray, drainage: Optional[np.ndarray],
           summary: Mapping[str, Any], lore: Mapping[str, Any], *, radius_km: float, seed: int,
           size: str = "balanced", names: Optional[Mapping[str, Any]] = None,
           specs: Optional[Mapping[str, Mapping[str, Any]]] = None,
           imported: Optional[Sequence[Mapping[str, Any]]] = None,
           seats_of: Optional[Mapping[str, Sequence[str]]] = None, sheet=None
           ) -> Tuple[Dict[str, Any], np.ndarray]:
    """Divide every realm that can be divided; returns (geometry, raster).

    ``sheet`` (world/planar_grid.py ``Sheet``) is a flat world's: its
    areas, seat spacing and floods are measured straight on the sheet, its
    east and west edges joined only on a torus. None (a globe) measures as
    it always did.

    ``seats_of`` (realm key -> settlement ids, a local rebuild's saved
    division, :func:`saved_seats`) offers a realm the towns it was seated
    among before the others, so those still on its ground seat it again.

    ``geometry`` is what ``provinces.json`` holds; the raster says which
    province (an index into ``geometry["provinces"]``) each cell is in.

    ``imported`` are provinces from the author's own map
    (``world.imported_structure.provinces``): a name and the town that seats
    it. A realm holding any of those towns is divided among exactly them (and
    its capital), each part keeping the author's name; the size setting does
    not add seats of its own there.
    """
    realm = np.asarray(realm)
    h, w = realm.shape
    elevation = np.asarray(elevation, dtype=np.float32)
    drainage = (np.zeros((h, w), np.float32) if drainage is None
                else np.asarray(drainage, dtype=np.float32))
    size = size if size in SIZES else "balanced"
    target = TARGET_KM2 * SIZES[size][0]
    per_province = SIZES[size][1]
    radius_km = float(radius_km)
    names = names if names is not None else (summary.get("names") or {})
    languages = names.get("languages") or {}
    specs = dict(specs or {})
    raster = np.full((h, w), -1, np.int16)
    rows: List[Dict[str, Any]] = []
    ruled = realm >= 0
    if not ruled.any():
        return _geometry(size, (h, w), rows, [], {}), raster
    k = _coarsening(int(ruled.sum()), w)
    lat = 90.0 - (np.arange(h) + 0.5) * 180.0 / h
    cell_km2 = (2.0 * math.pi * radius_km / w) * (math.pi * radius_km / h) * np.cos(np.radians(lat))
    if sheet is not None:
        cell_km2 = np.full(h, sheet.cell_km2(h, w))
    places = settlements(summary, names)
    by_realm: Dict[int, List[Dict[str, Any]]] = {}
    for place in places:
        if 0 <= place["row"] < h and 0 <= place["col"] < w and realm[place["row"], place["col"]] >= 0:
            by_realm.setdefault(int(realm[place["row"], place["col"]]), []).append(place)
    lore_realms = _realm_rows(lore)
    by_seat: Dict[str, Mapping[str, Any]] = {}
    for record in imported or ():
        seat_name = str(record.get("seat") or "").casefold()
        if seat_name and record.get("name"):
            by_seat.setdefault(seat_name, record)
    # Which settlements stand on each realm's ground, divided or not.
    held = {str(lore_realms[value]["id"]): [row["id"] for row in by_realm.get(value) or []]
            for value in sorted(lore_realms)}
    for value in sorted(lore_realms):
        cands = by_realm.get(value) or []
        lore_realm = lore_realms[value]
        mask = realm == value
        area = float((mask.sum(axis=1) * cell_km2).sum())
        want = min(-(-len(cands) // per_province), MAX_PER_REALM, int(round(area / target)))
        named = [row for row in cands if row["name"].casefold() in by_seat] if by_seat else []
        if named:
            # The author's own division: their seats, the capital always
            # among them, whatever this realm's size would have asked for.
            capital = _capital(cands, lore_realm, radius_km, sheet)
            want = min(len(named) + (0 if any(row is capital for row in named) else 1),
                       MAX_PER_REALM)
        if want < 2:
            continue
        capital = _capital(cands, lore_realm, radius_km, sheet)
        cands = [capital] + sorted((row for row in cands if row is not capital),
                                   key=lambda row: (row["tier"], -row["score"], row["id"]))
        if named:
            order = {row["id"]: index for index, row in enumerate(cands)}
            seats = sorted(([capital] + [row for row in named if row is not capital])[:want],
                           key=lambda row: order[row["id"]])
        else:
            kept = set((seats_of or {}).get(f"C{value + 1}") or ())
            if kept:
                # A local rebuild offers the towns it was seated among first,
                # so its borders stand where the edit did not reach.
                cands = cands[:1] + [row for row in cands[1:] if row["id"] in kept] \
                    + [row for row in cands[1:] if row["id"] not in kept]
            seats = _choose_seats(cands, want, 0.55 * math.sqrt(area / want), radius_km,
                                  lambda row: ((row["row"]) // k, row["col"] // k), sheet)
        if len(seats) < 2:
            continue
        labels = _flood(mask, seats, elevation, drainage, k, radius_km, sheet)
        key = f"C{value + 1}"
        terms = _terms_for(languages.get(key), specs)
        term = terms[zlib.crc32(f"{int(seed)}:{key}".encode()) % len(terms)]
        base = len(rows)
        for index, seat in enumerate(seats):
            cells = labels == index
            if not cells.any():
                continue
            rr, cc = np.nonzero(cells)
            inside = [row["id"] for row in by_realm[value] if labels[row["row"], row["col"]] == index]
            raster[cells] = len(rows)
            province_area = float(cell_km2[rr].sum())
            row = {
                "id": f"province_{seat['id']}", "realm_id": str(lore_realm["id"]), "realm_key": key,
                "seat_id": seat["id"], "seat": seat["name"], "capital": seat is capital,
                "term": term, "name": name_for(term, seat["name"]),
                "area_km2": int(round(province_area)),
                "share_pct": round(100.0 * province_area / max(area, 1e-9), 1),
                "settlements": inside, "label": _label_point(rr, cc, h, w, sheet),
            }
            record = by_seat.get(seat["name"].casefold()) if named else None
            if record is not None:
                row["name"] = row["imported_name"] = str(record["name"])[:NAME_LIMIT]
                row["source"] = str(record.get("source") or "import")
            rows.append(row)
        if len(rows) - base < 2:          # a flood that left one province divided nothing
            raster[raster >= base] = -1
            del rows[base:]
    return _geometry(size, (h, w), rows, borders(raster, rows), held), raster


def saved_seats(geometry: Optional[Mapping[str, Any]],
                renamed: Optional[Mapping[str, str]] = None) -> Dict[str, List[str]]:
    """Each divided realm's seats in a saved division, in its order.

    ``renamed`` (previous town id -> its id now, a rebuild's continuity
    pairs) follows a seat the rebuild moved or renumbered to the town it is
    now, and its realm with it; a seat the rebuild did not find is left out
    rather than read as whichever town now has its old number. A realm is
    keyed by its first capital (C1); one the pairs do not name keeps its
    key."""
    def now(ident: str) -> Optional[str]:
        return ident if renamed is None else renamed.get(ident)

    out: Dict[str, List[str]] = {}
    for row in (geometry or {}).get("provinces") or []:
        if row.get("realm_key") and row.get("seat_id") and not row.get("imported_name"):
            realm = now(str(row["realm_key"])) or str(row["realm_key"])
            seat = now(str(row["seat_id"]))
            if realm and seat:
                out.setdefault(realm, []).append(seat)
    return out


def _geometry(size: str, shape, rows, lines, held) -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "size": size, "shape": [int(shape[0]), int(shape[1])],
            "provinces": rows, "borders": lines, "realms": held}


# ---------------------------------------------------------------------------
# Borders as lines
# ---------------------------------------------------------------------------

def _chains(segments: List[Tuple[Tuple[int, int], Tuple[int, int]]]) -> List[List[Tuple[int, int]]]:
    adjacent: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    for a, b in segments:
        adjacent.setdefault(a, []).append(b)
        adjacent.setdefault(b, []).append(a)
    seen = set()
    chains = []
    ends = sorted(vertex for vertex, near in adjacent.items() if len(near) != 2)
    for start in ends + sorted(adjacent):
        for first in sorted(adjacent[start]):
            edge = (min(start, first), max(start, first))
            if edge in seen:
                continue
            seen.add(edge)
            chain, previous, current = [start], start, first
            while True:
                chain.append(current)
                near = adjacent[current]
                if len(near) != 2:
                    break
                following = near[1] if near[0] == previous else near[0]
                edge = (min(current, following), max(current, following))
                if edge in seen:
                    break
                seen.add(edge)
                previous, current = current, following
            chains.append(chain)
    return chains


def _smooth(points: List[Tuple[float, float]], rounds: int = 2) -> List[Tuple[float, float]]:
    closed = len(points) > 3 and points[0] == points[-1]
    for _ in range(rounds):
        if len(points) < 3:
            break
        out = [] if closed else [points[0]]
        for (y0, x0), (y1, x1) in zip(points, points[1:]):
            out.append((0.75 * y0 + 0.25 * y1, 0.75 * x0 + 0.25 * x1))
            out.append((0.25 * y0 + 0.75 * y1, 0.25 * x0 + 0.75 * x1))
        out.append(out[0] if closed else points[-1])
        points = out
    return points


def _simplify(points: List[Tuple[float, float]], tolerance: float) -> List[Tuple[float, float]]:
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ya, xa), (yb, xb) = points[a], points[b]
        length = math.hypot(yb - ya, xb - xa)
        best, where = -1.0, -1
        for i in range(a + 1, b):
            y, x = points[i]
            gap = (abs((xb - xa) * (ya - y) - (xa - x) * (yb - ya)) / length if length
                   else math.hypot(y - ya, x - xa))
            if gap > best:
                best, where = gap, i
        if where > 0 and best > tolerance:
            keep[where] = True
            stack.extend(((a, where), (where, b)))
    return [point for point, kept in zip(points, keep) if kept]


def borders(raster: np.ndarray, rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The lines between provinces of one realm, as [lon, lat] polylines."""
    if not rows:
        return []
    h, w = raster.shape
    step = max(1, w // 1440)
    grid = raster[::step, ::step].astype(np.int32)
    hq, wq = grid.shape
    realms = {realm: index for index, realm in enumerate(sorted({str(row["realm_id"]) for row in rows}))}
    realm_of = np.array([realms[str(row["realm_id"])] for row in rows] + [-1], dtype=np.int64)
    pairs: Dict[Tuple[int, int], List[Tuple[Tuple[int, int], Tuple[int, int]]]] = {}

    def collect(a, b, edge):
        differ = (a != b) & (a >= 0) & (b >= 0)
        differ &= realm_of[np.where(a >= 0, a, len(rows))] == realm_of[np.where(b >= 0, b, len(rows))]
        for r, c in zip(*np.nonzero(differ)):
            first, second = int(a[r, c]), int(b[r, c])
            pairs.setdefault((min(first, second), max(first, second)), []).append(edge(int(r), int(c)))

    collect(grid, np.roll(grid, -1, axis=1), lambda r, c: ((r, c + 1), (r + 1, c + 1)))
    collect(grid[:-1], grid[1:], lambda r, c: ((r + 1, c), (r + 1, c + 1)))
    lines = []
    for (a, b), segments in sorted(pairs.items()):
        polylines = []
        for chain in _chains(segments):
            points = _simplify(_smooth([(float(y), float(x)) for y, x in chain]), 0.2)
            polylines.append([[round(-180.0 + x * 360.0 / wq, 3), round(90.0 - y * 180.0 / hq, 3)]
                              for y, x in points])
        lines.append({"a": rows[a]["id"], "b": rows[b]["id"], "lines": polylines})
    return lines


# ---------------------------------------------------------------------------
# A world's provinces on disk
# ---------------------------------------------------------------------------

def _read(path: str, default):
    from .manifest import load_json
    try:
        return load_json(path)
    except (OSError, ValueError):
        return default


#: Provinces divided for a world whose folder did not take the files (a
#: read-only library, a full disk): real path -> (inputs, geometry, raster).
#: Readers are answered from here while the files are absent and the ground
#: they were divided from is unchanged; world/political_maps.py writes them
#: once the folder takes writes again.
HELD: Dict[str, Tuple[Any, Mapping[str, Any], Any]] = {}
#: What a held division was made from: when these move, it is stale.
HELD_INPUTS = ("world_data.npz", "lore_overrides.json")


def held(world_dir: str, store: Dict[str, Tuple[Any, ...]]) -> Optional[Tuple[Any, ...]]:
    """What ``store`` holds for this world, while its ground is unchanged."""
    root = os.path.realpath(world_dir)
    entry = store.get(root)
    if entry is None:
        return None
    from .freshness import input_stamp
    if entry[0] != input_stamp(root, HELD_INPUTS):
        store.pop(root, None)
        return None
    return entry[1:]


def write(world_dir: str, geometry: Mapping[str, Any], raster: np.ndarray) -> None:
    from .freshness import input_stamp
    from .manifest import atomic_savez_compressed, atomic_write_json
    root = os.path.realpath(world_dir)
    raster = np.asarray(raster, dtype=np.int16)
    # Held until both files are down: a folder that refuses them costs the
    # saved copy, never the reader's answer.
    HELD[root] = (input_stamp(root, HELD_INPUTS), geometry, raster)
    # A temporary file of its own: concurrent writers must not share one.
    atomic_savez_compressed(os.path.join(world_dir, RASTER), province=raster)
    atomic_write_json(os.path.join(world_dir, FILE), dict(geometry))
    HELD.pop(root, None)


def save_held(world_dir: str) -> bool:
    """Write the provinces held for this world; False when none are."""
    kept = held(world_dir, HELD)
    if kept is not None:
        write(world_dir, *kept)
    return kept is not None


def read(world_dir: str) -> Optional[Dict[str, Any]]:
    geometry = _read(os.path.join(world_dir, FILE), None)
    if geometry is None:
        kept = held(world_dir, HELD)
        geometry = copy.deepcopy(dict(kept[0])) if kept else None
    if not isinstance(geometry, dict) or geometry.get("schema_version") != SCHEMA_VERSION:
        return None
    return geometry


def read_raster(world_dir: str) -> Optional[np.ndarray]:
    """Which province each cell is in, as saved (or held), or None."""
    try:
        with np.load(os.path.join(world_dir, RASTER), allow_pickle=False) as data:
            return np.asarray(data["province"])
    except FileNotFoundError:
        kept = held(world_dir, HELD)
        return kept[1] if kept else None
    except (OSError, ValueError, KeyError):
        return None


def raster_saved(world_dir: str) -> bool:
    """Whether the province raster is on disk, or held for this world."""
    return os.path.isfile(os.path.join(world_dir, RASTER)) or held(world_dir, HELD) is not None


def divide_saved_world(world_dir: str, lore: Mapping[str, Any], size: str = "balanced"):
    """Divide a saved world from its own files; None when it cannot be read."""
    path = os.path.join(world_dir, "world_data.npz")
    try:
        with np.load(path, allow_pickle=False) as data:
            if not {"realm", "elevation"} <= set(data.files):
                return None
            realm = np.asarray(data["realm"])
            elevation = np.asarray(data["elevation"])
            drainage = np.asarray(data["drainage_km2"]) if "drainage_km2" in data.files else None
    except (OSError, ValueError):
        return None
    if realm.ndim != 2:
        return None
    summary = _read(os.path.join(world_dir, "world_summary.json"), {}) or {}
    config = _read(os.path.join(world_dir, "world_config.json"), {}) or {}
    from .tongues import specs_from_world_dir
    from .imported_structure import provinces as imported_provinces
    from .planar_grid import sheet_of
    return divide(realm, elevation, drainage, summary, lore,
                  radius_km=float(config.get("radius_km") or 6100.0),
                  seed=int(config.get("seed") or 0), size=size,
                  names=summary.get("names") or {}, specs=specs_from_world_dir(world_dir),
                  imported=imported_provinces(world_dir), sheet=sheet_of(config))


def geometry_for(world_dir: str, lore: Mapping[str, Any], overrides: Any) -> Dict[str, Any]:
    """The world's division as on disk, divided again first if the size the
    author asked for is not the one there (or it was never divided)."""
    size = clean_overrides(overrides)["size"]
    geometry = read(world_dir)
    if geometry is None or not raster_saved(world_dir) or geometry.get("size") != size:
        divided = divide_saved_world(world_dir, lore, size)
        if divided is None:
            return copy.deepcopy(geometry or {})
        geometry, raster = divided
        write(world_dir, geometry, raster)
    return copy.deepcopy(geometry)


def rows_for(world_dir: str, lore: Mapping[str, Any], overrides: Any) -> List[Dict[str, Any]]:
    return geometry_for(world_dir, lore, overrides).get("provinces") or []


def options() -> Dict[str, Any]:
    return {"sizes": [{"id": key, "label": SIZE_LABELS[key]} for key in SIZES]}
