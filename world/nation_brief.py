"""The realm roster: author canon entered before the generator invents over it.

The module and its file (``nation_brief.json``) keep their old names; the
author sees the *realm roster*, under Peoples in Create's Describe step.

CartoVox already takes a World Brief — topology, climate, coastlines — and
scores candidate seeds against it. It takes nothing about the people. Realms,
capitals, cultures and their relationships are invented wholesale, and an
author who already knows that the Hale sit on the northern coast and hate the
Vantish has no way to say so before the fact.

The roster is that list, and the word that matters is **constraint**. A flavour
prompt is a wish the generator may ignore; a constraint is answered. Every
request here gets one of three verdicts against the measured world:

    satisfied     the ground supports it and it was placed
    compromised   it was placed, but not as asked, and here is the difference
    impossible    the ground contradicts it, and here is why

The third verdict is the point of the module. Asked for a seafaring people in
the middle of a continent, CartoVox must not quietly grow them a coast, and must
not quietly drop the request either. It says the nearest water is eleven
hundred kilometres away and offers the choice back.

How it connects to what already exists
--------------------------------------

* **Names** go through `name_choices.json`, the same stable-identity path the
  naming studio uses, so a locked name is the name on every map, in the lore
  and in every export from the first committed revision. No parallel store.
* **Placement** supplies anchors to the existing hearth selection rather than
  replacing it: a requested homeland is taken first, and everything else is
  chosen the way it always was.
* **Validation** reuses the annotation primitive, so coordinates and text are
  checked the same way as everywhere else in CartoVox.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import annotations as anno
from .ui_text import Figure, Joined, Text, messages

SCHEMA_VERSION = 3

ROSTER_FILE = "nation_brief.json"

#: What a realm is *for*, and what the ground must offer to support it. Each
#: identity names a measurable requirement — that is what makes a request
#: answerable rather than decorative.
IDENTITIES: Dict[str, Dict[str, Any]] = {
    "maritime": {
        "label": Text("Maritime"),
        "needs": Text("open water within reach of the homeland"),
        "max_coast_km": 220.0,
    },
    "agrarian": {
        "label": Text("Agrarian"),
        "needs": Text("ground that will carry a harvest"),
        "min_suitability": 0.35,
    },
    "pastoral": {
        "label": Text("Pastoral"),
        "needs": Text("open grazing rather than forest or desert"),
        "min_suitability": 0.12,
    },
    "mercantile": {
        "label": Text("Mercantile"),
        "needs": Text("a coast or a navigable river to trade along"),
        "max_coast_km": 400.0,
    },
    "industrial": {
        "label": Text("Industrial"),
        "needs": Text("worked minerals within the homeland"),
        "min_resource": 0.30,
    },
    "magical": {
        "label": Text("Magical"),
        "needs": Text("a place of power near enough to matter"),
        "max_wonder_km": 900.0,
    },
}

#: Radius a homeland covers when the author gives a point rather than a region.
DEFAULT_HOMELAND_KM = 600.0
# The globe a border is measured on until its planet is chosen.
EARTH_RADIUS_KM = anno.EARTH_RADIUS_KM
MIN_HOMELAND_KM = 120.0
MAX_HOMELAND_KM = 3000.0

#: How far a pinned site may move to find land. A city placed on the canvas is
#: placed on the canvas, not on the finished world: the heightfield is read
#: back at the simulation's resolution and a coastline moves by a cell or two,
#: so a dot on a headland can come back in the water. Snapping this far keeps
#: the author's placement; further than this the point was drawn in open ocean,
#: and the honest answer is to say so rather than to relocate the city to
#: somewhere the author never chose.
#:
#: "A cell or two" is the real quantity, so the reach is stated in cells and
#: the kilometre figure is a floor for grids fine enough that two and a half
#: cells is less than it. A coarse diagnostic grid has coarse cells, and
#: refusing to cross one of them there would reject every pin on the map.
PINNED_SNAP_KM = 140.0
PINNED_SNAP_CELLS = 2.5

MAX_REALMS = 40
MAX_CITIES = 12

#: How a realm on the roster claims ground when its borders grow
#: (world/settlement.py, ``Settlements.build_realms``), as ``(default, low,
#: high)``. At the default the realm grows exactly as a generated one does,
#: and a roster that leaves them at it is written without them.
#:
#: * ``strength`` divides the travel cost of the realm's flood from its
#:   capital, so it outbids its neighbours for the ground between them and
#:   its writ runs ``strength`` times as far.
#: * ``naval_reach`` divides what open water costs it to cross, and scales
#:   how far offshore it takes islands facing its coast; 0 takes nothing
#:   across the sea.
#: * ``natural_borders`` multiplies what high mountains, great rivers and
#:   deserts cost it to cross: above 1 it stops at them, below 1 it spills
#:   over them.
REALM_POWERS: Dict[str, Tuple[float, float, float]] = {
    "strength": (1.0, 0.25, 4.0),
    "naval_reach": (1.0, 0.0, 4.0),
    "natural_borders": (1.0, 0.25, 4.0),
}


def realm_powers(realm: Mapping[str, Any]) -> Optional[Dict[str, float]]:
    """A roster realm's claim parameters, every one filled in, or None when
    they are all at their defaults (the realm grows as a generated one)."""
    out = {}
    for key, (default, low, high) in REALM_POWERS.items():
        try:
            value = float(realm.get(key, default))
        except (TypeError, ValueError):
            value = default
        if not math.isfinite(value):
            value = default
        out[key] = round(min(high, max(low, value)), 2)
    return None if all(out[key] == REALM_POWERS[key][0] for key in out) else out


def powers_by_id(roster: Mapping[str, Any]) -> Dict[str, Dict[str, float]]:
    """Every roster realm that claims ground other than the default way,
    keyed by its roster id (which its founding hearth carries as
    ``nation_realm_id``)."""
    out = {}
    for realm in roster.get("realms") or []:
        if isinstance(realm, Mapping) and realm.get("id"):
            powers = realm_powers(realm)
            if powers is not None:
                out[str(realm["id"])] = powers
    return out


def powers_by_realm(overrides: Any) -> Dict[str, Dict[str, float]]:
    """Every generated realm the author gave a way of claiming ground, keyed
    by its realm id (``C3``), from ``lore_overrides.json`` ``realm_powers``.

    A generated nation is not put on the roster to take them: the roster
    founds its realms in the founding-hearth slots, and a generated nation
    keeps its own capital, name and number. The record is author data keyed
    by the realm's id, so a rebuild carries it to the realm's number now, or
    to the released review when the realm is gone
    (world/name_continuity.carry_author_data)."""
    rows = overrides.get("realm_powers") if isinstance(overrides, Mapping) else None
    out = {}
    for key, value in (rows.items() if isinstance(rows, Mapping) else ()):
        if isinstance(value, Mapping) and re.fullmatch(r"C[1-9][0-9]*", str(key)):
            powers = realm_powers(value)
            if powers is not None:
                out[str(key)] = powers
    return out

VERDICTS = ("satisfied", "compromised", "impossible")
LANGUAGE_FAMILY_MODES = ("prefer", "lock")


def _identity(value: Any) -> Optional[str]:
    key = anno.text(value, 40).lower().replace(" ", "_")
    return key if key in IDENTITIES else None


def _normalise_realm(value: Mapping[str, Any], radius_km: float = EARTH_RADIUS_KM, sheet=None) -> Dict[str, Any]:
    homeland = value.get("homeland") or {}
    from .names import family_order
    requested_family = anno.text(value.get("language_family"), 60).lower()
    language_family = requested_family if requested_family in family_order() else None
    requested_mode = anno.text(value.get("language_family_mode"), 20).lower()
    language_family_mode = (
        requested_mode if requested_mode in LANGUAGE_FAMILY_MODES else "prefer")
    realm: Dict[str, Any] = {
        "id": anno.text(value.get("id"), 80) or anno.identifier("realm"),
        "name": anno.text(value.get("name"), 120),
        "capital": anno.text(value.get("capital"), 120),
        "cities": anno.unique_strings(value.get("cities"), limit=MAX_CITIES),
        "identity": _identity(value.get("identity")),
        "culture_theme": anno.text(value.get("culture_theme"), 400),
        "language_theme": anno.text(value.get("language_theme"), 200),
        "language_family": language_family,
        "language_family_mode": language_family_mode if language_family else None,
        "prefer_biomes": anno.unique_strings(value.get("prefer_biomes"), 12),
        "avoid_biomes": anno.unique_strings(value.get("avoid_biomes"), 12),
        "wants_resources": anno.unique_strings(value.get("wants_resources"), 12),
        "neighbours": anno.unique_strings(value.get("neighbours"), 12),
        "rivals": anno.unique_strings(value.get("rivals"), 12),
        "allies": anno.unique_strings(value.get("allies"), 12),
        "homeland": None,
        # The border the author traced for this realm, when it was drawn
        # rather than described. It is where the hearth is founded when no
        # capital was placed, and what the realm is measured against.
        "border": _border(value.get("border")),
        "warnings": [],
    }
    # The roster may state social canon without asking the physical model to
    # prove it. Keep a readable realm even if an old hand-edited design is
    # malformed; write/API entry points use validate_governments to refuse it.
    from .government import normalise as normalise_government
    try:
        government = normalise_government(value.get("government"))
    except ValueError as exc:
        realm["government_error"] = str(exc)
        realm["warnings"].append(f"The government design could not be read: {exc}")
    else:
        if government is not None:
            realm["government"] = government
    # The colour the author drew it in, which its realm keeps on every map
    # (world/nations.author_colours). Absent, the palette colours it, and a
    # roster without colours is written exactly as before.
    colour = _colour(value.get("colour"))
    if colour:
        realm["colour"] = colour
    if value.get("added") is True:
        # Founded on a built world (the Nations panel, the Sculptor's Realm
        # tool): one more nation, not one in place of a generated one.
        realm["added"] = True
    # How it claims ground, kept only when the author moved it off the
    # default, so a roster that never touched it is written as before.
    realm.update(realm_powers(value) or {})
    if realm["border"] and not (homeland.get("lat") is not None
                                and homeland.get("lon") is not None):
        # A border traced with no capital placed (the Sculptor's Realm tool,
        # "let CartoVox choose"): the homeland is the border's own middle,
        # sized to cover it, and the hearth is founded on the best ground
        # inside the border (`Ground.best_site`). Without one the realm was
        # never founded and its report blamed the sea.
        from .drawn_rivers import homeland_radius_km, polygon_centroid
        centre_lon, centre_lat = polygon_centroid(realm["border"])
        homeland = {"lat": centre_lat, "lon": centre_lon, "pinned": False,
                    "radius_km": homeland_radius_km(realm["border"], radius_km, sheet)}
    if requested_family and not language_family:
        realm["warnings"].append(
            f"{requested_family!r} is not an installed language family, so "
            "the realm will use World Brief and geographic language rules.")
    if not realm["name"]:
        raise ValueError("A realm on the roster needs a name")
    if homeland.get("lat") is not None and homeland.get("lon") is not None:
        # An unreadable homeland loses the homeland, not the realm. A realm
        # is still perfectly describable without one — it is simply placed
        # wherever the settlement model prefers — so dropping the whole
        # entry over one mistyped coordinate throws away the author's work.
        try:
            realm["homeland"] = {
                "lat": anno.latitude(homeland.get("lat")),
                "lon": anno.longitude(homeland.get("lon")),
                "radius_km": round(anno.number(
                    homeland.get("radius_km") or DEFAULT_HOMELAND_KM,
                    MIN_HOMELAND_KM, MAX_HOMELAND_KM, "homeland radius"), 1),
                # A homeland is normally a region to found *somewhere* in, and
                # the radius says how far that search may roam. Pinned, the
                # point is the site itself: the author did not describe a
                # neighbourhood, they put a city there. The radius still says
                # how big the realm is, because reconciliation reads the ground
                # across it; only the founding site stops being a search.
                "pinned": bool(homeland.get("pinned")),
            }
        except (TypeError, ValueError) as exc:
            realm["warnings"].append(
                f"The homeland could not be read ({exc}), so this realm is "
                "placed wherever the settlement model prefers.")
    return realm


def _colour(value: Any) -> Optional[str]:
    """A roster realm's colour as ``#rrggbb``; an unreadable one is dropped."""
    from .nations import clean_colour
    try:
        return clean_colour(value)
    except ValueError:
        return None


def _border(value: Any) -> Optional[List[List[float]]]:
    """A drawn border as `[[lon, lat], ...]`, or None."""
    from .drawn_rivers import normalise_realms
    rows = normalise_realms([{"name": "border", "points": value}])
    return rows[0]["points"] if rows else None


def fit_homelands(roster: Mapping[str, Any], radius_km: float) -> Dict[str, Any]:
    """A new world's roster, its drawn homelands sized on the world's own globe.

    A border is drawn before its planet is chosen, so the request sizes the
    homeland on an Earth (:func:`normalise`). Once the planet is known the
    same border covers less ground on a small world and more on a large one.
    A radius the author chose is not the one an Earth gives, and stays."""
    from .drawn_rivers import homeland_radius_km
    out = {**roster, "realms": [dict(realm) for realm in roster.get("realms") or []]}
    for realm in out["realms"]:
        homeland, border = realm.get("homeland"), realm.get("border")
        if homeland and border and homeland.get("radius_km") == homeland_radius_km(border, EARTH_RADIUS_KM):
            realm["homeland"] = {**homeland, "radius_km": homeland_radius_km(border, radius_km)}
    return out


def normalise(document: Any, radius_km: float = EARTH_RADIUS_KM, sheet=None) -> Dict[str, Any]:
    """Validate a realm roster, dropping realms it cannot read.

    One unreadable realm loses itself, not the author's whole roster — the
    rule every other author-data surface in CartoVox follows.

    ``radius_km`` is the globe a border's homeland is measured on: the saved
    world's own, or an Earth while the planet is still being chosen
    (:func:`fit_homelands`). A flat world's is measured on its ``sheet``.
    """
    document = document if isinstance(document, Mapping) else {}
    realms, skipped = anno.normalise_all(document.get("realms"),
                                         lambda row: _normalise_realm(row, radius_km, sheet))
    realms = realms[:MAX_REALMS]

    desired = document.get("desired_realm_count")
    if desired is not None:
        try:
            desired = int(anno.number(desired, 1, MAX_REALMS, "realm count"))
        except ValueError:
            desired = None

    # Names may only be locked once. Two realms claiming the same name would
    # put two different entities behind one identity in the registry.
    seen: Dict[str, str] = {}
    clashes = []
    for realm in realms:
        for label, name in (("realm", realm["name"]),
                            ("capital", realm["capital"])):
            if not name:
                continue
            key = name.strip().lower()
            if key in seen:
                clashes.append({"name": name, "claimed_by": seen[key],
                                "also_claimed_by": realm["name"],
                                "as": label})
            else:
                seen[key] = realm["name"]

    return {
        "schema_version": SCHEMA_VERSION,
        "title": anno.text(document.get("title"), 160),
        "notes": anno.text(document.get("notes"), 4000),
        "desired_realm_count": desired,
        "realms": realms,
        "name_clashes": clashes,
        "skipped_records": skipped,
    }


def validate_governments(document: Any) -> None:
    """Strict incoming-author-data guard, separate from tolerant legacy reads."""
    from .government import normalise as normalise_government
    if not isinstance(document, Mapping):
        return
    for realm in document.get("realms") or []:
        if isinstance(realm, Mapping):
            try:
                normalise_government(realm.get("government"))
            except ValueError as exc:
                name = anno.text(realm.get("name"), 120) or "Unnamed realm"
                raise ValueError(f"{name}: {exc}") from exc


# ---------------------------------------------------------------------------
# Measuring the ground a request lands on
# ---------------------------------------------------------------------------

def point_distance_km(grid, lat: float, lon: float) -> np.ndarray:
    """Great-circle distance from one coordinate to every cell, in km
    (straight across a flat world's sheet, world/planar_grid.py)."""
    if getattr(grid, "plane", False):
        east, north = grid.offsets_km(*grid.frame_point(float(lat), float(lon)))
        return np.hypot(east, north)
    latitude = math.radians(float(lat))
    longitude = math.radians(float(lon))
    centre = np.array([math.cos(latitude) * math.cos(longitude),
                       math.cos(latitude) * math.sin(longitude),
                       math.sin(latitude)])
    angle = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, centre),
                              -1.0, 1.0))
    return angle * float(grid.radius_km)


def _homeland_mask(grid, homeland: Mapping[str, Any]) -> np.ndarray:
    return (point_distance_km(grid, homeland["lat"], homeland["lon"])
            <= float(homeland["radius_km"]))


def _border_mask(grid, border: Optional[Sequence[Sequence[float]]]
                 ) -> Optional[np.ndarray]:
    if not border:
        return None
    from .drawn_rivers import polygon_mask
    mask = polygon_mask(border, grid.w, grid.h)
    return mask if mask.any() else None


class Ground:
    """What the measured world says about a place.

    Built once from a finished world or a preview, so a roster can be checked
    before committing to a long run and again afterwards against what the
    simulation actually did.
    """

    def __init__(self, grid, land, *, suitability=None, biome_id=None,
                 biome_names=None, resource=None, fantasy=None,
                 coast_km=None):
        self.grid = grid
        self.land = np.asarray(land, dtype=bool)
        self.suitability = suitability
        self.biome_id = biome_id
        self.biome_names = list(biome_names or [])
        self.resource = resource
        self.fantasy = fantasy
        if coast_km is None:
            from .sphere import jump_flood_distance
            coast_km, _seed = jump_flood_distance(grid, ~self.land)
        self.coast_km = np.asarray(coast_km, dtype=float)

    def describe(self, homeland: Mapping[str, Any], *,
                 border: Optional[Sequence[Sequence[float]]] = None
                 ) -> Dict[str, Any]:
        # A drawn realm is measured over the ground inside its border rather
        # than over a circle that reaches into its neighbours.
        drawn = _border_mask(self.grid, border)
        mask = drawn if drawn is not None else _homeland_mask(self.grid, homeland)
        on_land = mask & self.land
        out: Dict[str, Any] = {
            "cells": int(mask.sum()),
            "land_cells": int(on_land.sum()),
            "land_share": round(float(on_land.sum() / max(mask.sum(), 1)), 4),
        }
        if not on_land.any():
            out["nearest_land_km"] = None
            return out
        out["coast_distance_km"] = round(
            float(np.median(self.coast_km[on_land])), 1)
        out["nearest_coast_km"] = round(float(self.coast_km[on_land].min()), 1)
        if self.suitability is not None:
            values = np.asarray(self.suitability)[on_land]
            out["settlement_suitability"] = round(float(np.median(values)), 4)
            out["best_settlement_suitability"] = round(float(values.max()), 4)
        if self.biome_id is not None and self.biome_names:
            ids = np.asarray(self.biome_id)[on_land]
            unique, counts = np.unique(ids, return_counts=True)
            ordered = unique[np.argsort(counts)[::-1]]
            out["biomes"] = [self.biome_names[int(index)]
                             for index in ordered[:4]
                             if 0 <= int(index) < len(self.biome_names)]
        if self.resource is not None:
            out["resource_prospectivity"] = round(
                float(np.median(np.asarray(self.resource)[on_land])), 4)
        if self.fantasy is not None:
            out["fantasy_intensity"] = round(
                float(np.max(np.asarray(self.fantasy)[on_land])), 4)
        return out

    def best_site(self, homeland: Mapping[str, Any], *,
                  border: Optional[Sequence[Sequence[float]]] = None,
                  taken: Sequence[int] = ()) -> Optional[Tuple[int, int]]:
        """Where a homeland's founding hearth goes, if it can go anywhere.

        A described homeland is a region: take the most settleable land in it.
        A pinned one is a decision already made: take the land cell the author
        pointed at, or the nearest one to it if the coast has moved under the
        point since it was drawn. Suitability is not consulted for a pin — that
        is the whole difference between the two, and a pin that lands on poor
        ground is reported rather than quietly improved.

        A realm drawn with a border is founded inside that border. Its homeland
        circle is centred on the border's middle and sized to cover it, so on
        its own it reaches into the neighbours: two strips side by side both
        chose the same cell in the next realm over, one of them was dropped as
        a duplicate, and its drawn ground went to a stranger.

        `taken` cells are never chosen, so no two realms share a founding
        site.
        """
        taken = [int(index) for index in taken]
        if homeland.get("pinned"):
            return self.nearest_land_site(homeland["lat"], homeland["lon"], taken=taken)
        drawn = _border_mask(self.grid, border)
        if drawn is not None and (drawn & self.land).any():
            mask = drawn & self.land
        else:
            mask = _homeland_mask(self.grid, homeland) & self.land
        if not mask.any():
            return None
        score = (np.asarray(self.suitability, dtype=float)
                 if self.suitability is not None
                 else np.ones(self.land.shape))
        working = np.where(mask, score, -1.0).reshape(-1)
        if taken:
            working[taken] = -2.0
        index = int(np.argmax(working))
        if working[index] < -1.0:
            return None
        return divmod(index, self.grid.w)

    def snap_reach_km(self) -> float:
        """How far a pin may travel on this grid to find land."""
        cell_km = math.pi * float(self.grid.radius_km) / max(self.grid.h, 1)
        return max(PINNED_SNAP_KM, PINNED_SNAP_CELLS * cell_km)

    def nearest_land_site(self, lat: float, lon: float,
                          reach_km: Optional[float] = None,
                          taken: Sequence[int] = (),
                          ) -> Optional[Tuple[int, int]]:
        """The land cell nearest a coordinate, within the snap reach, and not
        one of ``taken`` (flat indexes of cells another place stands on)."""
        reach_km = self.snap_reach_km() if reach_km is None else reach_km
        distance = point_distance_km(self.grid, lat, lon)
        working = np.where(self.land, distance, np.inf)
        if len(taken):
            working.reshape(-1)[list(taken)] = np.inf
        index = int(np.argmin(working))
        if not np.isfinite(working.reshape(-1)[index]) \
                or float(working.reshape(-1)[index]) > float(reach_km):
            return None
        return divmod(index, self.grid.w)

    def snap_distance_km(self, lat: float, lon: float) -> Optional[float]:
        """How far the nearest land is from a coordinate, for reporting."""
        distance = point_distance_km(self.grid, lat, lon)
        working = np.where(self.land, distance, np.inf)
        best = float(working.min())
        return None if not np.isfinite(best) else best


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------

def _finding(request: str, verdict: str, detail: str,
             remedy: str = "") -> Dict[str, Any]:
    if verdict not in VERDICTS:
        raise ValueError(f"Unknown verdict {verdict!r}")
    finding = {"request": request, "verdict": verdict, "detail": detail,
               "remedy": remedy}
    # The detail and remedy are said in the reader's language from the
    # message saved beside them (world/ui_text.py).
    said = messages(finding, ("detail", "remedy"))
    if said:
        finding["i18n"] = said
    return finding


def _biome(name: str) -> str:
    """A measured biome by its catalogue name; an author's own word as written."""
    from .biomes import BIOME_NAMES
    return Text(name) if name in BIOME_NAMES else name


def reconcile_realm(realm: Mapping[str, Any], ground: Ground) -> Dict[str, Any]:
    """Check one realm's requests against the ground, and say what happened."""
    findings: List[Dict[str, Any]] = []
    homeland = realm.get("homeland")
    measured: Dict[str, Any] = {}

    if not homeland:
        findings.append(_finding(
            "homeland", "compromised",
            Text("No homeland was given, so this realm is placed wherever the "
                 "settlement model prefers."),
            Text("Choose Pin homeland on map, then click where this realm should begin.")))
    else:
        measured = ground.describe(homeland, border=realm.get("border"))
        if not measured.get("land_cells"):
            findings.append(_finding(
                "homeland", "impossible",
                Text("The homeland covers no land at all — it is open water."),
                Text("Move it, or widen the radius until it reaches a shore.")))
        else:
            share = measured.get("land_share", 0.0)
            findings.append(_finding(
                "homeland", "satisfied" if share > 0.25 else "compromised",
                Text("{cells} land cells inside the homeland ({share}% of it).",
                     cells=measured["land_cells"], share=Figure(share * 100, ".0f")),
                "" if share > 0.25 else
                Text("Mostly water; the realm will crowd onto what land there is.")))

    identity = realm.get("identity")
    if identity and measured.get("land_cells"):
        findings.append(_check_identity(identity, measured))
    elif identity and homeland:
        findings.append(_finding(
            f"identity:{identity}", "impossible",
            Text("The homeland covers no land, so this identity cannot be judged."),
            Text("Move it onto land, or widen it until it reaches some.")))
    elif identity:
        # No homeland at all is a different thing from a homeland at sea, and
        # saying "there is no land in the homeland" when none was given reads
        # as a contradiction of the finding directly above it.
        findings.append(_finding(
            f"identity:{identity}", "compromised",
            Text("{identity} cannot be checked without a homeland, so it is taken on trust.",
                 identity=IDENTITIES[identity]["label"]),
            Text("Use Pin homeland on map to choose its starting area, then check again.")))

    language_family = realm.get("language_family")
    language_mode = realm.get("language_family_mode")
    if language_family:
        label = language_family.title()
        if language_mode == "lock":
            findings.append(_finding(
                f"language_family:{language_family}", "satisfied",
                Text("{family} is locked to this realm's founding hearth.", family=label),
                Text("A realm lock overrides broader World Brief exclusions; "
                     "review any conflict in the language-intent report.")))
        else:
            findings.append(_finding(
                f"language_family:{language_family}", "satisfied",
                Text("{family} is preferred for this realm. Nearby hearths may "
                     "still share a family and borrow words geographically.", family=label),
                Text("Use Lock when this family must be exact.")))

    for biome in realm.get("prefer_biomes") or []:
        present = biome.lower() in [name.lower()
                                    for name in measured.get("biomes") or []]
        findings.append(_finding(
            f"prefer:{biome}", "satisfied" if present else "compromised",
            Text("{biome} is among the dominant biomes of this homeland.", biome=_biome(biome))
            if present else
            Text("{biome} is not among the dominant biomes of this homeland.", biome=_biome(biome)),
            "" if present else
            Text("The homeland is mostly {biomes}.", biomes=Joined(
                [_biome(name) for name in measured.get("biomes") or []] or [Text("unmeasured|biomes")],
                ", "))))

    for biome in realm.get("avoid_biomes") or []:
        present = biome.lower() in [name.lower()
                                    for name in measured.get("biomes") or []]
        findings.append(_finding(
            f"avoid:{biome}", "impossible" if present else "satisfied",
            Text("{biome} dominates this homeland.", biome=_biome(biome))
            if present else
            Text("{biome} does not dominate this homeland.", biome=_biome(biome)),
            Text("Move the homeland or drop the restriction.") if present else ""))

    from .government import design as government_design
    authored = government_design(realm.get("government"))
    return {"realm": realm.get("name"), "id": realm.get("id"),
            "measured": measured, "findings": findings,
            **({"government_design": authored} if authored is not None else {})}


def _check_identity(identity: str, measured: Mapping[str, Any]) -> Dict[str, Any]:
    spec = IDENTITIES[identity]
    label = spec["label"]
    request = f"identity:{identity}"

    if "max_coast_km" in spec:
        distance = measured.get("nearest_coast_km")
        if distance is None:
            return _finding(request, "compromised",
                            Text("The distance to open water could not be measured."))
        if distance <= spec["max_coast_km"]:
            return _finding(request, "satisfied",
                            Text("{identity} suits this ground: open water is {km} km away.",
                                 identity=label, km=Figure(distance, ".0f")))
        return _finding(
            request, "impossible",
            Text("{identity} needs {needs}, and the nearest open water is "
                 "{km} km from this homeland.",
                 identity=label, needs=spec["needs"], km=Figure(distance, ".0f")),
            Text("Move the homeland toward a coast, widen it until it reaches "
                 "one, or choose an inland identity."))

    if "min_suitability" in spec:
        value = measured.get("best_settlement_suitability")
        if value is None:
            return _finding(request, "compromised",
                            Text("Settlement suitability was not measured here."))
        if value >= spec["min_suitability"]:
            return _finding(request, "satisfied",
                            Text("{identity} suits this ground: it will carry settlement at {value}.",
                                 identity=label, value=Figure(value, ".2f")))
        return _finding(
            request, "impossible",
            Text("{identity} needs {needs}, and the best ground in this "
                 "homeland scores {value}.",
                 identity=label, needs=spec["needs"], value=Figure(value, ".2f")),
            Text("Move the homeland to better country, or choose an identity that "
                 "does not depend on the harvest."))

    if "min_resource" in spec:
        value = measured.get("resource_prospectivity")
        if value is None:
            return _finding(request, "compromised",
                            Text("This world has no resource survey to check."))
        if value >= spec["min_resource"]:
            return _finding(request, "satisfied",
                            Text("{identity} suits this ground: prospectivity is {value}.",
                                 identity=label, value=Figure(value, ".2f")))
        return _finding(
            request, "impossible",
            Text("{identity} needs {needs}, and this homeland's "
                 "prospectivity is {value}.",
                 identity=label, needs=spec["needs"], value=Figure(value, ".2f")),
            Text("Move the homeland onto worked ground, or choose another "
                 "identity."))

    if "max_wonder_km" in spec:
        intensity = measured.get("fantasy_intensity")
        if intensity is None:
            return _finding(request, "compromised",
                            Text("This world has no fantasy layer to check."))
        if intensity >= 0.25:
            return _finding(request, "satisfied",
                            Text("{identity} suits this ground: something of power "
                                 "reaches {value} here.",
                                 identity=label, value=Figure(intensity, ".2f")))
        return _finding(
            request, "compromised",
            Text("{identity} wants {needs}; the strongest here is {value}.",
                 identity=label, needs=spec["needs"], value=Figure(intensity, ".2f")),
            Text("The realm can still be magical by its own telling; the ground "
                 "simply does not supply a reason."))

    return _finding(request, "compromised", Text("{identity} was not checked.", identity=label))


def reconcile(roster: Mapping[str, Any], ground: Ground,
              founded: Optional[Sequence[str]] = None,
              unfounded_reason: str = "") -> Dict[str, Any]:
    """Check a whole roster and report what the world can and cannot honour.

    ``founded`` is what the build did: the ids of the realms a hearth now
    carries, and ``unfounded_reason`` a setting that founded none. Without it the report judges the ground alone, which is all a check made
    before a build can do.
    """
    realms = list(roster.get("realms") or [])
    reports = [reconcile_realm(realm, ground) for realm in realms]
    if founded is not None:
        founded = {str(realm_id) for realm_id in founded}
        for realm, report in zip(realms, reports):
            if str(realm.get("id")) in founded:
                continue
            # Every other finding is about the ground; this one is about the
            # world. A realm no hearth carries has its name and capital on
            # nothing, and saying only that its homeland was "satisfied"
            # would be the quiet drop this report exists to refuse.
            report["findings"].insert(0, _finding(
                "founded", "impossible",
                *_unfounded(realm, report, unfounded_reason)))

    counts = {verdict: 0 for verdict in VERDICTS}
    for report in reports:
        for finding in report["findings"]:
            counts[finding["verdict"]] += 1

    # Relationships are checked between realms rather than against ground.
    known = {realm["name"].strip().lower() for realm in realms}
    # Each kind is its own sentence: chopping the plural gave "as a allie".
    def unknown(kind: str, name: str, other: str) -> Text:
        if kind == "allies":
            return Text("{realm} names {other} as an ally, but no realm by that name is on this roster.",
                        realm=name, other=other)
        if kind == "rivals":
            return Text("{realm} names {other} as a rival, but no realm by that name is on this roster.",
                        realm=name, other=other)
        return Text("{realm} names {other} as a neighbour, but no realm by that name is on this roster.",
                    realm=name, other=other)

    relationship_findings = []
    for realm in realms:
        for kind in ("neighbours", "rivals", "allies"):
            for other in realm.get(kind) or []:
                if other.strip().lower() not in known:
                    relationship_findings.append(_finding(
                        f"{kind}:{other}", "impossible",
                        unknown(kind, realm["name"], other),
                        Text("Add it to the roster, or correct the spelling.")))
                    counts["impossible"] += 1

    for clash in roster.get("name_clashes") or []:
        relationship_findings.append(_finding(
            f"name:{clash['name']}", "impossible",
            Text("{name} is claimed by both {first} and {second}.", name=clash["name"],
                 first=clash["claimed_by"], second=clash["also_claimed_by"]),
            Text("One name can only belong to one thing in the registry.")))
        counts["impossible"] += 1

    desired = roster.get("desired_realm_count")
    if desired is not None and desired != len(realms):
        relationship_findings.append(_finding(
            "desired_realm_count",
            "compromised",
            Text("{desired} realms were asked for and {count} are described.",
                 desired=desired, count=len(realms)),
            Text("The rest are invented by the settlement model.")))
        counts["compromised"] += 1

    return {
        "schema_version": SCHEMA_VERSION,
        "realms": reports,
        "brief_findings": relationship_findings,
        "counts": counts,
        "settled": counts["impossible"] == 0,
        "note": ("Every request gets a verdict. An impossible one is neither "
                 "quietly dropped nor quietly granted — the ground is "
                 "reported and the choice stays with you."),
    }


def _unfounded(realm: Mapping[str, Any], report: Mapping[str, Any],
               reason: str = "") -> Tuple[str, str]:
    """Why a realm on the roster has no hearth, and what the author can do."""
    if reason:
        return (Text("No realm was founded for it: {reason}, so its border, name "
                     "and capital were left out.", reason=reason),
                Text("Set Towns and settlements to Generated towns or Only the "
                     "places I place (Realms & settlements on the world dashboard)."))
    measured = report.get("measured") or {}
    if (realm.get("border") or realm.get("homeland")) and not measured.get("land_cells"):
        if realm.get("border"):
            detail = Text("Its border encloses no land — it was drawn over open water — "
                          "so no realm could be founded there, and its name and capital "
                          "are on nothing.")
        else:
            detail = Text("Its homeland encloses no land — it was drawn over open water — "
                          "so no realm could be founded there, and its name and capital "
                          "are on nothing.")
        return (detail, Text("Move the border or homeland onto land."))
    return (Text("No hearth was left to found it, so its name and capital are on "
                 "nothing."), Text("Raise the number of founding hearths, or pin this "
                                   "realm's homeland."))


# ---------------------------------------------------------------------------
# Placement and names
# ---------------------------------------------------------------------------

def anchors(roster: Mapping[str, Any], ground: Ground) -> List[Dict[str, Any]]:
    """Cells the settlement model should take first, one per pinned homeland.

    Anchors do not replace hearth selection. They are placed before it, and
    everything else is chosen exactly as it always was, so a roster that pins
    two realms on a sixteen-realm world leaves fourteen to the simulation.
    """
    realms = list(roster.get("realms") or [])
    sites: Dict[int, Tuple[int, int]] = {}
    taken: List[int] = []
    # Pinned capitals choose first -- a point the author chose outranks a
    # region someone else's search happens to prefer -- and no two realms
    # are founded on one cell. The anchors still come out in roster order.
    for position in sorted(range(len(realms)), key=lambda i: not (
            realms[i].get("homeland") or {}).get("pinned")):
        realm = realms[position]
        if not realm.get("homeland"):
            continue
        site = ground.best_site(realm["homeland"], border=realm.get("border"),
                                taken=taken)
        if site is None:
            continue
        sites[position] = site
        taken.append(int(site[0]) * int(ground.grid.w) + int(site[1]))
    out = []
    for position, realm in enumerate(realms):
        if position not in sites:
            continue
        homeland = realm["homeland"]
        row, column = sites[position]
        out.append({
            "realm": realm.get("name"),
            "id": realm.get("id"),
            "row": int(row),
            "column": int(column),
            "index": int(row) * int(ground.grid.w) + int(column),
            "tier": "cradle",
            # The name only travels with the anchor when the author put the
            # city at a point rather than somewhere in a region; a described
            # homeland still has its capital named by proximity afterwards,
            # because there is no one cell it belongs to.
            "name": (realm.get("capital") or "") if homeland.get("pinned") else "",
            "pinned": bool(homeland.get("pinned")),
            **({"added": True} if realm.get("added") else {}),
            "moved_km": round(float(_grid_km(
                ground.grid, float(homeland["lat"]), float(homeland["lon"]),
                float(ground.grid.lat2d_deg[row, column]),
                float(ground.grid.lon2d_deg[row, column]))), 1),
        })
    return out


def name_locks(roster: Mapping[str, Any]) -> Dict[str, Any]:
    """Locked names, in the shape `name_choices.json` already understands.

    Routed through the existing stable-identity path rather than a parallel
    store, so a name entered on the roster is the name on every map, in the
    lore and in every export from the first committed revision.
    """
    entities: Dict[str, Any] = {}
    for index, realm in enumerate(roster.get("realms") or [], 1):
        if realm.get("name"):
            entities[f"realm:{realm['id']}"] = {
                "name": realm["name"],
                "kind": "realm",
                "source": "nation_brief",
                "locked": True,
            }
        if realm.get("capital"):
            entities[f"capital:{realm['id']}"] = {
                "name": realm["capital"],
                "kind": "city",
                "source": "nation_brief",
                "locked": True,
            }
        for order, city in enumerate(realm.get("cities") or [], 1):
            entities[f"city:{realm['id']}:{order}"] = {
                "name": city,
                "kind": "city",
                "source": "nation_brief",
                "locked": True,
            }
    return {"entities": entities, "banned": []}


def _near_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """How far apart two places are, for choosing the nearer: straight on the
    sheet a flat world's caller measures on (world/planar_grid.py
    ``measuring``), else a great circle."""
    from .planar_grid import current_sheet
    sheet = current_sheet()
    if sheet is not None:
        return sheet.km(lat1, lon1, lat2, lon2)
    return _great_circle_km(lat1, lon1, lat2, lon2)


def _grid_km(grid, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Ground km between two points of ``grid``'s world: a great circle on a
    globe, straight across a flat world's sheet (world/planar_grid.py)."""
    if getattr(grid, "plane", False):
        from .planar_grid import sheet_of
        return sheet_of(grid).km(lat1, lon1, lat2, lon2)
    return _great_circle_km(lat1, lon1, lat2, lon2, float(grid.radius_km))


def _great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float,
                     radius_km: float = EARTH_RADIUS_KM) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    d = math.radians(lon2 - lon1)
    cos = math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(d)
    return float(math.acos(max(-1.0, min(1.0, cos))) * radius_km)


def resolve_name_locks(roster: Mapping[str, Any], cradles: Sequence[Mapping[str, Any]],
                       secondary: Sequence[Mapping[str, Any]] = (),
                       towns: Sequence[Mapping[str, Any]] = (),
                       realm_grid=None,
                       city_sites: Optional[Mapping[str, Sequence[float]]] = None,
                       ) -> Dict[str, Any]:
    """The roster's names, keyed by the stable ids the maps and pages use.

    `name_locks` records what the author asked for under the roster's own realm
    ids, which nothing downstream can look up: the registry keys realms and
    capitals `C1`, `C2`… in hearth order and the other settlements `s1`, `t1`…
    Once the settlement model has run, each realm on the roster is the hearth that
    carries its `nation_realm_id`, so the names can be written in the shape
    `apply_name_choices` reads. A city on the roster takes the realm's own
    settlement nearest the place it was drawn, or the first of them when the
    roster had no place in mind; a realm that holds no other settlement lends
    the name to nothing rather than to a stranger's town.
    """
    entities: Dict[str, Any] = {}
    realms = [realm for realm in (roster.get("realms") or []) if isinstance(realm, dict)]
    by_id = {str(realm.get("id")): realm for realm in realms if realm.get("id")}
    sites = {str(name).strip().lower(): (float(where[0]), float(where[1]))
             for name, where in (city_sites or {}).items()
             if isinstance(where, (list, tuple)) and len(where) >= 2}

    locked_names: set = set()

    def lock(key: str, name: Any) -> None:
        text = str(name or "").strip()
        if text and key not in entities:
            entities[key] = {"selected": text, "name": text, "kind": key.split(":")[0].rstrip("s"),
                             "source": "nation_brief", "locked": True}
            locked_names.add(text.lower())

    def owner_at(record: Mapping[str, Any]) -> Optional[int]:
        if realm_grid is None:
            return None
        try:
            row, col = int(record.get("row")), int(record.get("col"))
            return int(realm_grid[row, col])
        except (TypeError, ValueError, IndexError, KeyError):
            return None

    settlements = ([(f"s{i}", rec) for i, rec in enumerate(secondary, 1)]
                   + [(f"t{i}", rec) for i, rec in enumerate(towns, 1)])
    taken: set = set()

    # A settlement standing on a cell the author pinned already knows its own
    # name, and takes it before anything is matched by proximity. This is the
    # difference between a drawn town and a listed one: the roster names a city
    # the realm has somewhere, so the nearest of the realm's settlements is
    # the best guess available, but a city drawn on the canvas *is* a place,
    # and guessing at it would move a name the author had already placed.
    for key, record in settlements:
        pinned = str(record.get("pinned_name") or "").strip()
        if pinned:
            taken.add(key)
            lock(f"cities:{key}", pinned)
    for index, cradle in enumerate(cradles):
        realm = by_id.get(str(cradle.get("nation_realm_id") or ""))
        if realm is None:
            continue
        lock(f"realms:C{index + 1}", realm.get("name"))
        lock(f"cities:C{index + 1}", realm.get("capital"))
        owned = [(key, rec) for key, rec in settlements
                 if key not in taken and owner_at(rec) == index]
        for city in realm.get("cities") or []:
            # Already standing on its own pinned cell; handing the same name
            # to a second settlement would put the town on the map twice.
            if str(city).strip().lower() in locked_names:
                continue
            if not owned:
                break
            where = sites.get(str(city).strip().lower())
            if where is not None:
                key, _rec = min(owned, key=lambda item: _near_km(
                    where[0], where[1], float(item[1].get("lat", 0.0)),
                    float(item[1].get("lon", 0.0))))
            else:
                key = owned[0][0]
            owned = [item for item in owned if item[0] != key]
            taken.add(key)
            lock(f"cities:{key}", city)
    return {"entities": entities, "banned": []}


def merge_drawn_realms(realms: Sequence[Mapping[str, Any]],
                       drawn: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The roster's realms with the borders drawn for them folded in, by name.

    An author who names a realm on the roster and then draws its border on the
    canvas has described one realm twice, not two realms. The drawn row used
    to be dropped as a duplicate, which left the roster's entry with no border,
    no homeland and no capital site: it was never founded, so the border, the
    name and the capital all vanished from the world together. Measured on two
    realms drawn with capitals and also named on the roster: 0 of 2 borders
    held, neither name nor capital anywhere on the map.

    The drawing decides where: its border, its homeland (pinned when a capital
    was placed) and the capital it placed. The roster decides who: identity,
    language, relations and anything else it describes. A realm the roster
    already carries a border for is left as it is.
    """
    by_name = {str(row.get("name") or "").strip().lower(): row for row in drawn}
    out: List[Dict[str, Any]] = []
    for realm in realms:
        row = by_name.get(str(realm.get("name") or "").strip().lower())
        if row is None or realm.get("border"):
            out.append(dict(realm))
            continue
        merged = dict(realm)
        merged["border"] = [list(point) for point in row.get("border") or []]
        merged["drawn"] = True
        drawn_home = row.get("homeland") or None
        # A capital placed on the canvas outranks a pin: it is where the city
        # is, where a pin is where to look for one.
        if drawn_home and (drawn_home.get("pinned") or not realm.get("homeland")):
            merged["homeland"] = dict(drawn_home)
        if row.get("capital"):
            merged["capital"] = row["capital"]
        cities = [str(city) for city in (row.get("cities") or [])]
        cities += [str(city) for city in (realm.get("cities") or [])
                   if str(city).strip().lower() not in {c.strip().lower() for c in cities}]
        merged["cities"] = [city for city in cities
                            if city.strip().lower() != str(merged.get("capital") or "").strip().lower()
                            ][:MAX_CITIES]
        out.append(merged)
    return out


def unhomed_realms(roster: Mapping[str, Any],
                   placed: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Realms on the roster with nowhere of their own, in roster order.

    A realm described by name alone -- no homeland pin and no border -- is,
    by the roster's own promise, "placed wherever the settlement model
    prefers". No anchor carried it, so nothing did: the name and capital were
    locked against a hearth id no hearth ever held, and the realm vanished.
    These rows let the settlement model's own best hearths take the names.
    A realm that *was* given a place the ground refused (a homeland at sea)
    is not here: moving it somewhere the author never chose would be the
    quiet grant the roster exists to refuse, and reconciliation reports it.
    """
    anchored = {str(anchor.get("id")) for anchor in placed if anchor.get("id")}
    return [{"id": realm.get("id"), "realm": realm.get("name")}
            for realm in roster.get("realms") or []
            if not realm.get("homeland") and not realm.get("border")
            and str(realm.get("id")) not in anchored]


def load_roster(world_dir: str) -> Dict[str, Any]:
    from .drawn_rivers import (roster_from_drawing, drawn_cities_from_recipe,
                               drawn_realms_from_recipe)
    from .manifest import read_json
    from .planar_grid import sheet_of
    from .region_worlds import globe_radius_km
    radius_km, sheet = globe_radius_km(world_dir), sheet_of(world_dir)
    roster = normalise(read_json(os.path.join(world_dir, ROSTER_FILE), {}), radius_km, sheet)
    # A realm traced on the canvas is founded inside the border it was
    # traced with. A roster whose realm lost its border (written before the
    # border travelled with the realm, or before a drawn realm with the same
    # name was merged rather than dropped) finds it again, by name, in the
    # drawing saved beside the world -- with the capital placed inside it.
    if any(not realm.get("border") for realm in roster["realms"]):
        drawn = drawn_realms_from_recipe(world_dir)
        if drawn:
            roster["realms"] = merge_drawn_realms(
                roster["realms"],
                roster_from_drawing(drawn, drawn_cities_from_recipe(world_dir), radius_km, sheet))
    return roster


def roster_revision(world_dir: str) -> str:
    """The revision a saved world's roster was read at. The Nations panel and
    the map editor save the whole roster, so a save names the revision it
    read and the route refuses one made from an older copy."""
    from .manifest import content_revision
    return content_revision(os.path.join(world_dir, ROSTER_FILE))


def save_roster(world_dir: str, document: Any) -> Dict[str, Any]:
    from .manifest import atomic_write_json
    from .planar_grid import sheet_of
    from .region_worlds import globe_radius_km
    validate_governments(document)
    roster = normalise(document, globe_radius_km(world_dir), sheet_of(world_dir))
    if os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        # A realm put on the roster of a world already built is added to its
        # nations. Taking one of the founding slots instead, as a roster
        # written before the first build does, dropped the weakest generated
        # nation at the rebuild, its secondary realms and the name the author
        # had given it with it.
        from .manifest import read_json
        before = read_json(os.path.join(world_dir, ROSTER_FILE), {}) or {}
        held = {str(row.get("id")) for row in before.get("realms") or []
                if isinstance(row, Mapping)}
        for realm in roster["realms"]:
            if str(realm["id"]) not in held:
                realm["added"] = True
    atomic_write_json(os.path.join(world_dir, ROSTER_FILE), roster)
    return roster


def ground_from_world(world_dir: str) -> Ground:
    """Build a Ground from a finished world's saved fields."""
    from .biomes import BIOME_NAMES
    from .config import load_saved_config
    from .manifest import read_json

    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    with np.load(path, allow_pickle=False) as data:
        def field(name):
            return np.asarray(data[name]) if name in data.files else None
        elevation = field("elevation")
        if elevation is None:
            raise ValueError("This world's data grid has no elevation")
        land = field("land")
        land = (np.asarray(land, dtype=bool) if land is not None
                else elevation > 0.0)
        height, width = elevation.shape
        from .grid_for import grid_for
        grid = grid_for(cfg, width, height, float(getattr(cfg, "radius_km", 6100.0)))
        return Ground(grid, land, suitability=field("suitability"),
                      biome_id=field("biome_id"), biome_names=BIOME_NAMES,
                      resource=field("resource_prospectivity"),
                      fantasy=field("fantasy_intensity"))


def check(world_dir: str, document: Any) -> Dict[str, Any]:
    """Validate a roster and reconcile it against a world, without saving."""
    from .planar_grid import sheet_of
    from .region_worlds import globe_radius_km
    validate_governments(document)
    roster = normalise(document, globe_radius_km(world_dir), sheet_of(world_dir))
    report = reconcile(roster, ground_from_world(world_dir))
    return {"brief": roster, "report": report,
            "anchors": anchors(roster, ground_from_world(world_dir))}
