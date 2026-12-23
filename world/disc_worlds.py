"""Disc worlds: one flat, round world with an Edge (docs/design/disc-worlds.md).

Create's *A disc world* is a region world (world/region_worlds.py) whose
region is the cap round its hidden globe's north pole, laid flat on the
equal-area plane centred on the pole: the globe's parallels are rings round
the hub, its meridians spokes, and its belts of sun, wind and rain become
rings. This module is the disc's part of the region world:

* **The disc's settings** (:func:`clean_disc`): its diameter, where the sun
  goes (over the rim: a cold hub and a warm rim with seasons, day and night;
  over the hub: a warm hub and a cold rim, no seasons and no night), how many
  climates it spans from hub to rim, where its warmest ring falls and how
  wide its warm band is (:func:`climate_rings`), and how its Edge is drawn.
* **Its hidden globe** (:func:`host_overrides`): sized so the cap is the
  disc, with ``world_shape = "disc"`` (world/disc_shape.py) putting its land
  on the disc and a ring of sea along the rim.
* **Its region** (:func:`extent`): the cap, framed a little past the rim so
  the Edge shows.
* **The Edge** (:func:`edge_paint`): outside the rim, drawn the same on every
  raster the region draws.
* **Where a place is** (:func:`hub_reading`): its distance from the hub and
  its bearing, rather than the hidden globe's degrees.
* **Two faces** (``faces: "two"``, world/disc_faces.py): a disc with a back,
  its globe's south polar cap laid flat as a second region
  (:func:`extent` with ``face="back"``), lit by a coin-flip or a sun
  circling the rim, its peoples optionally unaware of the front's.

The region engine does the rest unchanged.
"""

from __future__ import annotations

import base64
import io
import math
import os
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

from . import disc_shape

#: The diameters Create offers, km.
SIZE_PRESETS: Tuple[Dict[str, Any], ...] = (
    {"id": "2000km", "diameter_km": 2000.0},
    {"id": "3000km", "diameter_km": 3000.0},
    {"id": "5000km", "diameter_km": 5000.0},
    {"id": "7500km", "diameter_km": 7500.0},
)
#: Where the sun goes: over the rim is the globe's own sun seen from above
#: its pole; over the hub is a star standing over the pole for good.
SUNS = ("rim", "hub")
#: How far the disc reaches from its hub, in degrees of its globe's arc.
SPANS: Dict[str, float] = {"wide": 70.0, "middle": 50.0, "narrow": 30.0}
EDGES = ("falls", "ice")
#: What a disc's climate will be, from where its sun goes and its span: said
#: on the sheet beside the menus (measured on Sketch globes, docs/scientific-
#: evidence/disc-worlds-2026-11-05). A sun over the rim with its warmest ring
#: left toward the rim leaves the hub polar: a narrow disc is then the cold
#: cap of its globe (WARM_SAYS for a ring moved in).
CLIMATE_SAYS = {
    ("rim", "wide"): "From polar ice at the hub to warm, dry subtropics at the rim.",
    ("rim", "middle"): "From polar ice at the hub to a mild temperate rim.",
    ("rim", "narrow"): "Cold all over: ice at the hub, tundra and boreal forest at the rim.",
    ("hub", "wide"): "From a hot, wet hub to a cold rim near freezing.",
    ("hub", "middle"): "From a hot hub to a cool temperate rim.",
    ("hub", "narrow"): "Warm all over, a little cooler toward the rim.",
}
#: Where the warmest ring falls under a sun circling over the rim, as a
#: share of the rim's arc out from the hub: ``rim`` is the globe's own belts
#: (an icy hub, the warmth growing toward the rim, the warmest ring at the
#: rim or past it), ``hub`` a warm hub under the circling sun, with seasons
#: and nights. Past the warmest ring the disc cools again. A sun standing
#: over the hub always warms the hub.
WARM_RINGS: Dict[str, Optional[float]] = {"rim": None, "outer": 2.0 / 3.0,
                                          "middle": 0.5, "hub": 0.0}
#: How wide the warm band is: the usual band runs from the warmest ring to
#: polar cold at the hub (or, round a warm hub, at the rim), and a narrow or
#: wide one packs or spreads the climates by this much (world/disc_shape.py
#: ``climate_lat_deg``). The globe's own belts are the usual band round its
#: equator.
BANDS: Dict[str, float] = {"usual": 1.0, "narrow": 1.5, "wide": 0.65}
#: Under a sun standing over the hub the light never fails before the rim:
#: it stands at least this high there, however narrow the warm band.
HUB_SUN_RIM_ALTITUDE_DEG = 5.0
#: What a disc's climate will be when its warmest ring is moved in from the
#: rim, and what a narrow or wide warm band adds.
WARM_SAYS = {
    "outer": "A cold hub, a warm ring two-thirds of the way out, and a cooler rim past it.",
    "middle": "A cold hub and a cold rim, with a warm ring halfway between them.",
    "hub": "A warm hub under the circling sun, cooling toward the rim, with seasons and nights.",
}
BAND_SAYS = {
    ("rim", "narrow"): "The warm band is narrow: the climates lie in close rings.",
    ("rim", "wide"): "The warm band is wide: the climates are spread out in broad rings.",
    ("hub", "narrow"): "The warmth falls away quickly out from the hub.",
    ("hub", "wide"): "The warmth reaches far out toward the rim.",
}
#: A cold ring placed between the hub and the rim, as a share of the rim's
#: arc out from the hub (world/disc_shape.py ``cold_ring_deg``): the disc is
#: coldest on it and warms toward both the hub and the rim. ``none`` places
#: none. Under a sun circling over the rim only.
COLD_RINGS: Dict[str, Optional[float]] = {"none": None, "inner": 1.0 / 3.0,
                                          "middle": 0.5, "outer": 2.0 / 3.0}
#: ``custom`` places the warmest ring or the cold ring at a distance of the
#: author's own (``warm_km``, ``cold_km``), and sets the warm band's width
#: (``band_km``: how far the climate takes to go from the ring's to the
#: other extreme).
CUSTOM = "custom"
COLD_SAYS = {
    "inner": "A warm hub, a cold ring a third of the way out, and a warmer rim past it.",
    "middle": "A warm hub and a warm rim, with a cold ring halfway between them.",
    "outer": "A warm hub, a cold ring two-thirds of the way out, and a warmer rim past it.",
}
DEFAULTS = {"size": "3000km", "sun": "rim", "span": "wide", "edge": "falls",
            "warm": "rim", "band": "usual", "cold": "none",
            "faces": "one", "light": "flip", "lean": "temperate"}
#: How many faces a disc has: one, or a front and a back (world/disc_faces.py).
FACE_COUNTS = ("one", "two")
#: The share of the disc that is land, when the author sets one
#: (``target_land_fraction``, the other shaped workshops' own range): its
#: globe's sea level is solved for it over the disc alone
#: (world/tectonics.py). Unset, the planet and the words decide, as before.
LAND_SHARE = (0.05, 0.9)
#: What a two-sided disc's climate will be, from its light and its lean.
FACES_SAYS = {
    ("flip", "warm"): "Each face lit evenly as it turns to the sun: warm all over, with mild seasons, the two faces' days and seasons opposite.",
    ("flip", "temperate"): "Each face lit evenly as it turns to the sun: temperate all over, the front's summer the back's winter and its day the back's night.",
    ("flip", "cool"): "Each face lit evenly as it turns to the sun: cool all over with long winters, the two faces' days and seasons opposite.",
    ("edge", None): "Both faces lit low by a sun circling the rim: cold hubs, warm rims, the front's day the back's night.",
}
#: What the unaware flag adds.
UNAWARE_SAYS = "The two faces' peoples do not know each other: no realm, trade or tongue crosses the Edge."

#: A disc of this diameter or more is built on a Quick globe, a smaller one
#: on a Sketch (region worlds' rule: world/region_worlds.py QUICK_FROM_KM).
QUICK_FROM_KM = 5000.0
#: The globe's radius limits (world/config.py LIMITS ``radius_km``).
GLOBE_RADIUS_KM = (800.0, 40000.0)
#: The frame reaches this far past the rim, so the Edge and a little of the
#: dark beyond are on the map; never past the region frame's reach.
FRAME_PAST_RIM = 1.06
MAX_FRAME_ARC_DEG = 74.5

#: A star standing over the hub carries less heat outward than a turning
#: globe's belts would, so its rim is cold (measured on a Sketch disc at a
#: 70 degree rim: 25.6 °C at the hub, about 3 °C near the rim).
HUB_SUN_OVERRIDES = {"illumination_mode": "fixed", "substellar_lat_deg": 90.0,
                     "substellar_lon_deg": 0.0, "heat_transport_passes": 2,
                     "temp_profile_exponent": 1.0}

#: The Edge, drawn past the rim: its band's width as a share of the rim's
#: radius, and never under this many pixels.
EDGE_BAND_SHARE = 0.014
EDGE_BAND_MIN_PX = 3.0
#: The dark beyond the Edge.
VOID_RGB = np.array([13.0, 16.0, 24.0])
FOAM_RGB = np.array([236.0, 244.0, 248.0])
MIST_RGB = np.array([120.0, 150.0, 172.0])
ICE_RGB = np.array([214.0, 232.0, 242.0])
ICE_SHADOW_RGB = np.array([132.0, 164.0, 186.0])

PREVIEW_PIXELS = 384


class DiscWorldError(ValueError):
    """A disc world request this app cannot make."""


# ---------------------------------------------------------------------------
# The disc's settings
# ---------------------------------------------------------------------------

def _choice(body: Mapping[str, Any], name: str, offered) -> str:
    value = body.get(name)
    if value in (None, ""):
        return DEFAULTS[name]
    if value not in offered:
        raise DiscWorldError(f"Choose one of the offered options for the disc's {name}")
    return str(value)


def clean_disc(body: Mapping[str, Any]) -> Dict[str, Any]:
    """A disc's settings from a request (``body["disc"]`` or the body):
    ``size`` a preset id or ``diameter_km``, and ``sun``, ``span``, ``edge``,
    each a default when not given. Raises :class:`DiscWorldError` for a disc
    that cannot be made, saying why."""
    raw = body.get("disc") if isinstance(body.get("disc"), Mapping) else body
    preset = str(raw.get("size") or "")
    row = next((p for p in SIZE_PRESETS if p["id"] == preset), None)
    if row is not None:
        diameter = row["diameter_km"]
    elif raw.get("diameter_km") not in (None, ""):
        try:
            diameter = float(raw.get("diameter_km"))
        except (TypeError, ValueError):
            raise DiscWorldError("The disc's diameter must be a number of km") from None
        if not math.isfinite(diameter):
            raise DiscWorldError("The disc's diameter must be a number of km")
    else:
        diameter = next(p for p in SIZE_PRESETS if p["id"] == DEFAULTS["size"])["diameter_km"]
    faces = _choice(raw, "faces", FACE_COUNTS)
    two = faces == "two"
    # A two-sided disc's light is its own (world/disc_faces.py): the sun's
    # place and the rings are a one-faced disc's.
    sun = DEFAULTS["sun"] if two else _choice(raw, "sun", SUNS)
    span = _choice(raw, "span", SPANS)
    edge = _choice(raw, "edge", EDGES)
    rim_deg = SPANS[span]
    rim_km = diameter / 2.0
    placed = {"warm": DEFAULTS["warm"], "band": DEFAULTS["band"]} if two \
        else clean_rings(raw, sun, rim_km)
    ring, scale, cold_deg = placed_rings(dict(placed, sun=sun, rim_deg=rim_deg,
                                              rim_km=rim_km))
    radius = globe_radius_km(rim_km, rim_deg)
    if radius < GLOBE_RADIUS_KM[0]:
        smallest = 2.0 * GLOBE_RADIUS_KM[0] * 2.0 * math.sin(math.radians(rim_deg) / 2.0)
        raise DiscWorldError(f"A disc this small cannot span this many climates: "
                             f"choose a narrower span or a disc at least "
                             f"{math.ceil(smallest / 10.0) * 10:,.0f} km across")
    from .region_maps import MAX_SIDE_KM
    if 2.0 * rim_km * FRAME_PAST_RIM > MAX_SIDE_KM:
        raise DiscWorldError(f"A disc is at most {MAX_SIDE_KM / FRAME_PAST_RIM:,.0f} km across")
    out = {"diameter_km": round(diameter, 3), "rim_km": round(rim_km, 3),
           "sun": sun, "span": span, "rim_deg": rim_deg, "edge": edge,
           **placed,
           "warm_ring_deg": round(ring, 4), "climate_scale": round(scale, 4),
           **({"cold_ring_deg": round(cold_deg, 4)} if cold_deg > 0.0 else {}),
           "globe_radius_km": round(radius, 3),
           "preset": row["id"] if row else None}
    if two:
        out.update(clean_faces(raw))
    land = clean_land_share(raw)
    if land is not None:
        out["target_land_fraction"] = land
    return out


def clean_land_share(raw: Mapping[str, Any]) -> Optional[float]:
    """The disc's land share (:data:`LAND_SHARE`), or None when not set."""
    value = raw.get("target_land_fraction")
    if value in (None, ""):
        return None
    try:
        share = float(value)
    except (TypeError, ValueError):
        share = math.nan
    if isinstance(value, bool) or not math.isfinite(share) \
            or not LAND_SHARE[0] <= share <= LAND_SHARE[1]:
        raise DiscWorldError(f"The disc's land share must be from {LAND_SHARE[0]:g} to {LAND_SHARE[1]:g}")
    return round(share, 4)


def clean_faces(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """A two-sided disc's own settings: its ``light`` (a coin-flip or a sun
    circling the rim), a coin-flip's ``lean`` (FLIP_LEANS) and whether its
    faces' peoples are ``unaware`` of each other."""
    from .disc_faces import FLIP_LEANS, LIGHTS
    light = _choice(raw, "light", LIGHTS)
    out: Dict[str, Any] = {"faces": "two", "light": light,
                           "unaware": bool(raw.get("unaware") is True)}
    if light == "flip":
        lean = _choice(raw, "lean", FLIP_LEANS)
        out.update(lean=lean, lean_deg=FLIP_LEANS[lean])
    return out


def two_sided(disc: Optional[Mapping[str, Any]]) -> bool:
    """Whether a disc record has a back."""
    return isinstance(disc, Mapping) and disc.get("faces") == "two"


def _km(raw: Mapping[str, Any], name: str, rim_km: float, low: float = 0.0) -> float:
    """A distance of the author's own on the disc, km, held to the disc."""
    try:
        value = float(raw.get(name))
    except (TypeError, ValueError):
        raise DiscWorldError(f"Give the disc's {name} as a number of km") from None
    if not math.isfinite(value):
        raise DiscWorldError(f"Give the disc's {name} as a number of km")
    return round(min(max(value, low), float(rim_km)), 1)


def clean_rings(raw: Mapping[str, Any], sun: str, rim_km: float) -> Dict[str, Any]:
    """Where a disc's warm and cold rings fall, from a request: ``warm``
    (WARM_RINGS, or ``custom`` with ``warm_km``), ``band`` (BANDS, or
    ``custom`` with ``band_km``) and ``cold`` (COLD_RINGS, or ``custom``
    with ``cold_km``). A sun standing over the hub always warms the hub, so
    it takes neither a warm ring nor a cold one; a cold ring takes the warm
    ring's place."""
    hub = sun == "hub"
    cold = DEFAULTS["cold"] if hub else _choice(raw, "cold", (*COLD_RINGS, CUSTOM))
    warm = DEFAULTS["warm"] if hub or cold != "none" \
        else _choice(raw, "warm", (*WARM_RINGS, CUSTOM))
    band = _choice(raw, "band", (*BANDS, CUSTOM))
    out: Dict[str, Any] = {"warm": warm, "band": band}
    if cold != "none":
        out["cold"] = cold
    if warm == CUSTOM:
        out["warm_km"] = _km(raw, "warm_km", rim_km)
    if cold == CUSTOM:
        # A cold ring on the hub is the usual cold hub: placed, it lies out.
        out["cold_km"] = _km(raw, "cold_km", rim_km, low=0.05 * float(rim_km))
    if band == CUSTOM:
        out["band_km"] = _km(raw, "band_km", rim_km, low=0.05 * float(rim_km))
    return out


def placed_rings(disc: Mapping[str, Any]) -> Tuple[float, float, float]:
    """A disc's warm ring, scale and cold ring as its globe reads them
    (``disc_warm_ring_deg``, ``disc_climate_scale``, ``disc_cold_ring_deg``)
    from its record's choices (:func:`clean_rings`)."""
    sun = disc["sun"]
    rim_deg = float(disc["rim_deg"])
    rim_km = float(disc["rim_km"])
    band = disc.get("band") or DEFAULTS["band"]
    reach = (float(disc["band_km"]) / rim_km * rim_deg) if band == CUSTOM else None
    cold = disc.get("cold") or DEFAULTS["cold"]
    if sun == "rim" and cold != "none":
        share = (float(disc["cold_km"]) / rim_km) if cold == CUSTOM else COLD_RINGS[cold]
        at = share * rim_deg
        if reach is None:
            # The usual band warms the farther of the hub and the rim to the
            # equator's climate.
            reach = max(at, rim_deg - at) / BANDS[band]
        return 90.0, _held_scale(90.0 / reach), at
    warm = disc.get("warm") or DEFAULTS["warm"]
    if warm == CUSTOM and sun == "rim":
        ring = float(disc["warm_km"]) / rim_km * rim_deg
        if reach is None:
            usual = 90.0 / (ring if ring > 0.0 else rim_deg)
            return ring, _held_scale(usual * BANDS[band]), 0.0
        return ring, _held_scale(90.0 / reach), 0.0
    if reach is None:
        ring, scale = climate_rings(sun, warm, band, rim_deg)
        return ring, scale, 0.0
    if sun == "hub":
        # As climate_rings: the star stays above the rim's horizon.
        least = (90.0 - HUB_SUN_RIM_ALTITUDE_DEG) / rim_deg
        scale = _held_scale(min(90.0 / reach, max(least, BANDS["usual"])))
        return 90.0 / scale, scale, 0.0
    share = WARM_RINGS[warm]
    if share is None:
        return 90.0, _held_scale(90.0 / reach), 0.0
    return share * rim_deg, _held_scale(90.0 / reach), 0.0


#: The ring spacing a disc's globe takes (world/config.py LIMITS).
SCALE_LIMITS = (0.4, 6.0)


def _held_scale(scale: float) -> float:
    return min(max(float(scale), SCALE_LIMITS[0]), SCALE_LIMITS[1])


def climate_rings(sun: str, warm: str, band: str, rim_deg: float) -> Tuple[float, float]:
    """Where a disc's warm and cold rings fall, as its globe reads them
    (``disc_warm_ring_deg``, ``disc_climate_scale``): the arc from the hub
    of the ring with the climate of the equator, and the degrees of climate
    a degree of arc crosses. The defaults are the globe's own belts, 90 and
    1: its equator past the rim, its pole the hub."""
    factor = BANDS[band]
    if sun == "hub":
        # The star stands over the hub: the climate falls from the pole's
        # sunlight there, faster for a narrow band, but the star stays above
        # the rim's horizon (HUB_SUN_RIM_ALTITUDE_DEG).
        reach = (90.0 - HUB_SUN_RIM_ALTITUDE_DEG) / float(rim_deg)
        scale = min(factor, max(reach, BANDS["usual"]))
        return 90.0 / scale, scale
    share = WARM_RINGS[warm]
    if share is None:
        # The globe's equator, past the rim; the hub its pole.
        return 90.0, factor
    ring = share * float(rim_deg)
    # The usual band is polar at the hub, or round a warm hub at the rim.
    usual = 90.0 / (ring if ring > 0.0 else float(rim_deg))
    return ring, usual * factor


#: A built disc's warm ring, band and cold ring, as the Climate panel asks
#: to move them (world/climate_lab.py apply_plan), and how a change of each
#: is written. A ``custom`` choice reads its distance from ``<name>_km``.
RING_CHANGES = {"disc_warm": ("warm", WARM_RINGS, "The warmest ring"),
                "disc_band": ("band", BANDS, "The warm band"),
                "disc_cold": ("cold", COLD_RINGS, "The cold ring")}
RING_WORDS = {"rim": "toward the rim", "outer": "two-thirds of the way out",
              "middle": "halfway out", "hub": "at the hub", "inner": "a third of the way out",
              "usual": "usual", "narrow": "narrow", "wide": "wide", "none": "none"}
#: The config field each choice moves first, as the panel names it.
RING_FIELDS = {"warm": "disc_warm_ring_deg", "band": "disc_climate_scale",
               "cold": "disc_cold_ring_deg"}


def _ring_word(disc: Mapping[str, Any], key: str) -> Any:
    """How a ring choice is said: its words, or a distance of the author's
    own as ``{"km": n}`` (world/climate_lab.py says it in km)."""
    value = disc.get(key) or DEFAULTS[key]
    if value == CUSTOM:
        return {"km": float(disc[f"{key}_km"])}
    return RING_WORDS[value]


def ring_changes(disc: Mapping[str, Any], asked: Mapping[str, Any]
                 ) -> Tuple[Dict[str, float], Dict[str, Any], Dict[str, Any]]:
    """Moving a built disc's warmest ring, its cold ring or the width of its
    warm band: ``asked`` holds ``disc_warm``, ``disc_cold`` and
    ``disc_band`` choices (WARM_RINGS, COLD_RINGS, BANDS, or ``custom``
    with ``disc_warm_km``, ``disc_cold_km``, ``disc_band_km``). Returns the
    config fields that change, each change as the Climate panel describes
    it (``{"label", "field", "from", "to"}``), and the disc's record as it
    will be. Raises :class:`DiscWorldError` for a choice not offered; a sun
    standing over the hub always warms the hub."""
    raw: Dict[str, Any] = {key: disc.get(key) for key in ("warm", "band", "cold")}
    raw.update({f"{key}_km": disc.get(f"{key}_km") for key in ("warm", "band", "cold")})
    for name, (key, offered, _label) in RING_CHANGES.items():
        if name not in asked:
            continue
        value = str(asked[name])
        if value not in offered and value != CUSTOM:
            raise DiscWorldError(f"Choose one of the offered options for the disc's {key}")
        if disc["sun"] == "hub" and key in ("warm", "cold") and value != DEFAULTS[key]:
            raise DiscWorldError("A sun standing over the hub always warms the hub")
        raw[key] = value
        if value == CUSTOM:
            raw[f"{key}_km"] = asked.get(f"{name}_km", disc.get(f"{key}_km"))
        if key == "cold" and value != "none":
            # A cold ring takes the warm ring's place.
            raw["warm"] = DEFAULTS["warm"]
        if key == "warm" and value != DEFAULTS["warm"]:
            raw["cold"] = DEFAULTS["cold"]
    placed = clean_rings({k: v for k, v in raw.items() if v is not None}, disc["sun"],
                         float(disc["rim_km"]))
    out = {key: value for key, value in disc.items()
           if key not in ("warm", "band", "cold", "warm_km", "band_km", "cold_km",
                          "cold_ring_deg")}
    out.update(placed)
    ring, scale, cold_deg = placed_rings(out)
    out.update(warm_ring_deg=round(ring, 4), climate_scale=round(scale, 4))
    if cold_deg > 0.0:
        out["cold_ring_deg"] = round(cold_deg, 4)
    changed: Dict[str, Any] = {}
    for name, (key, _offered, label) in RING_CHANGES.items():
        before, after = _ring_word(disc, key), _ring_word(out, key)
        if before != after:
            changed[name] = {"label": label, "field": RING_FIELDS[key],
                             "from": before, "to": after}
    fields = {}
    if out["warm_ring_deg"] != disc.get("warm_ring_deg", 90.0):
        fields["disc_warm_ring_deg"] = out["warm_ring_deg"]
    if out["climate_scale"] != disc.get("climate_scale", 1.0):
        fields["disc_climate_scale"] = out["climate_scale"]
    if out.get("cold_ring_deg", 0.0) != disc.get("cold_ring_deg", 0.0):
        fields["disc_cold_ring_deg"] = out.get("cold_ring_deg", 0.0)
    return fields, changed, out


def climate_says(disc: Mapping[str, Any]) -> Tuple[str, Optional[str]]:
    """What a disc's climate will be, in a sentence, and what its warm
    band adds (``None`` for the usual band)."""
    words = climate_words(disc)
    said = [row["key"].format(**row["values"]) for row in words]
    return said[0], (said[1] if len(said) > 1 else None)


def climate_words(disc: Mapping[str, Any]) -> list:
    """:func:`climate_says` as messages for the reader's language: each a
    ``{"key", "values"}`` (a distance of the author's own is a value)."""
    if two_sided(disc):
        light = disc.get("light") or DEFAULTS["light"]
        key = (light, disc.get("lean") or DEFAULTS["lean"]) if light == "flip" else (light, None)
        out = [{"key": FACES_SAYS[key], "values": {}}]
        if disc.get("unaware"):
            out.append({"key": UNAWARE_SAYS, "values": {}})
        return out
    sun = disc["sun"]
    warm = disc.get("warm") or DEFAULTS["warm"]
    band = disc.get("band") or DEFAULTS["band"]
    cold = disc.get("cold") or DEFAULTS["cold"]
    said, values = None, {}
    if sun == "rim" and cold == CUSTOM:
        said, values = COLD_KM_SAYS, {"km": f"{float(disc['cold_km']):,.0f}"}
    elif sun == "rim" and cold != "none":
        said = COLD_SAYS.get(cold)
    elif sun == "rim" and warm == CUSTOM:
        said, values = WARM_KM_SAYS, {"km": f"{float(disc['warm_km']):,.0f}"}
    elif sun == "rim":
        said = WARM_SAYS.get(warm)
    out = [{"key": said or CLIMATE_SAYS[(sun, disc["span"])], "values": values}]
    if band == CUSTOM:
        out.append({"key": BAND_KM_SAYS, "values": {"km": f"{float(disc['band_km']):,.0f}"}})
    elif BAND_SAYS.get((sun, band)):
        out.append({"key": BAND_SAYS[(sun, band)], "values": {}})
    return out


#: What a ring placed at a distance of the author's own says.
WARM_KM_SAYS = "The warmest ring lies {km} km from the hub, cooling away from it on both sides."
COLD_KM_SAYS = "A cold ring lies {km} km from the hub, warmer toward the hub and toward the rim."
BAND_KM_SAYS = "The climate takes {km} km to go from the ring's to the other extreme."


def globe_radius_km(rim_km: float, rim_deg: float) -> float:
    """The hidden globe's radius whose cap of arc ``rim_deg`` lies flat as a
    disc of radius ``rim_km`` on the equal-area plane (its plane radius is
    2R sin(arc / 2))."""
    return float(rim_km) / (2.0 * math.sin(math.radians(rim_deg) / 2.0))


def size_label(disc: Mapping[str, Any]) -> str:
    """``A disc 3,000 km across``: how a card says the disc's size."""
    return f"A disc {float(disc['diameter_km']):,.0f} km across"


def region_size(disc: Mapping[str, Any]) -> Dict[str, Any]:
    """The disc's size in the region world's own terms."""
    d = float(disc["diameter_km"])
    return {"width": d, "height": d, "unit": "km", "width_km": d, "height_km": d,
            "preset": None}


def host_tier(disc: Mapping[str, Any]) -> str:
    return "quick" if float(disc["diameter_km"]) >= QUICK_FROM_KM else "sketch"


def host_overrides(disc: Mapping[str, Any]) -> Dict[str, Any]:
    """The hidden globe's settings: its radius, the disc's shape, and for a
    sun over the hub, a star standing over the pole."""
    out: Dict[str, Any] = {"world_shape": "disc", "disc_rim_deg": float(disc["rim_deg"]),
                           "radius_km": float(disc["globe_radius_km"])}
    if disc.get("target_land_fraction") is not None:
        # The author's land share wins over the planet's and the words'.
        out["target_land_fraction"] = float(disc["target_land_fraction"])
    if two_sided(disc):
        # A back: its globe's south cap, lit as its light says; its peoples
        # kept apart from the front's when they are unaware of them.
        out.update({"disc_faces": 2, "disc_face_light": str(disc.get("light") or "flip")})
        if disc.get("lean_deg") is not None:
            out["disc_flip_lean_deg"] = float(disc["lean_deg"])
        if disc.get("unaware"):
            out["continent_contact"] = "out_of_contact"
        return out
    if disc["sun"] == "hub":
        out.update(HUB_SUN_OVERRIDES)
    # Warm and cold rings placed apart from the globe's belts; left alone,
    # the request is as it always was.
    ring = float(disc.get("warm_ring_deg", 90.0))
    scale = float(disc.get("climate_scale", 1.0))
    cold = float(disc.get("cold_ring_deg", 0.0))
    if ring != 90.0 or scale != 1.0 or cold > 0.0:
        out.update({"disc_warm_ring_deg": ring, "disc_climate_scale": scale})
    if cold > 0.0:
        out["disc_cold_ring_deg"] = cold
    return out


def frame_arc_deg(disc: Mapping[str, Any]) -> float:
    """The arc from the pole the disc's frame reaches: a little past the rim."""
    half = math.radians(float(disc["rim_deg"])) / 2.0
    reach = min(FRAME_PAST_RIM * math.sin(half), math.sin(math.radians(MAX_FRAME_ARC_DEG) / 2.0))
    return 2.0 * math.degrees(math.asin(reach))


def extent(disc: Mapping[str, Any], face: str = "front") -> Dict[str, Any]:
    """The disc's region: the cap round the pole, all the way round, which
    the region maps frame centred on the pole. A two-sided disc's ``back``
    is the cap round the south pole, framed turned half round so it lines
    up with the front through the disc (world/disc_faces.py)."""
    if face == "back":
        return {"kind": "rectangle", "west": -180.0, "east": -180.0, "south": -90.0,
                "north": round(-90.0 + frame_arc_deg(disc), 6), "face": "back"}
    return {"kind": "rectangle", "west": -180.0, "east": -180.0,
            "south": round(90.0 - frame_arc_deg(disc), 6), "north": 90.0}


def plan(disc: Mapping[str, Any], room: Mapping[str, int]) -> Dict[str, Any]:
    """Each detail level's finest cell and estimate on this machine, and the
    globe's tier and build time, before there is a world."""
    from . import region_maps as rm
    from .region_worlds import HOST_GRIDS, PEOPLES_SECONDS, host_seconds
    tier = host_tier(disc)
    globe_seconds = host_seconds(tier)
    rows, _cols = HOST_GRIDS[tier]
    radius = float(disc["globe_radius_km"])
    world_cell = math.pi * radius / rows
    shape = rm.region_shape(rm.clean_extent(extent(disc)), radius)
    levels = {}
    level_steps = {level: rm.frame_steps(shape, rm.level_chain(world_cell, shape.side_km, level))
                   for level in rm.LEVEL_ORDER}
    estimates = rm.level_estimates(level_steps, room)
    for level, steps in level_steps.items():
        estimate = estimates[level]
        levels[level] = {
            "cells_across": rm.DETAIL_LEVELS[level],
            "cell_m": round(float(steps[-1].frame.cell_km) * 1000.0, 1),
            "width": steps[-1].frame.w, "height": steps[-1].frame.h,
            "steps": [{"kind": sf.kind, "cell_km": round(sf.frame.cell_km, 4)} for sf in steps],
            "estimate": estimate,
            "total_seconds": round(globe_seconds + estimate["seconds"] + PEOPLES_SECONDS, 1),
        }
    says, band_says = climate_says(disc)
    return {"disc": dict(disc), "label": size_label(disc),
            "climate_says": says, "climate_band_says": band_says,
            "climate_words": climate_words(disc),
            "host": {"tier": tier, "seconds": globe_seconds,
                     "cell_km": round(world_cell, 2), "radius_km": round(radius, 1)},
            "levels": levels, "estimate_basis": rm.ESTIMATE_BASIS,
            "physics_floor_km": rm.PHYSICS_FLOOR_KM}


# ---------------------------------------------------------------------------
# The words
# ---------------------------------------------------------------------------

#: Words on the disc sheet that choose its settings, longest first, each read
#: once. An icy rim is a rim far from the sun: the sun stands over the hub.
DISC_WORDS: Tuple[Tuple[str, str, str], ...] = (
    ("falls off the edge", "edge", "falls"), ("falling off the edge", "edge", "falls"),
    ("pours over the edge", "edge", "falls"), ("wall of ice", "edge", "ice"),
    ("ice wall", "edge", "ice"), ("rimfall", "edge", "falls"), ("waterfall", "edge", "falls"),
    ("sun over the hub", "sun", "hub"), ("sun above the hub", "sun", "hub"),
    ("sun over the rim", "sun", "rim"), ("sun circles the rim", "sun", "rim"),
    ("icy rim", "sun", "hub"), ("frozen rim", "sun", "hub"), ("cold rim", "sun", "hub"),
    ("warm hub", "sun", "hub"), ("hot hub", "sun", "hub"), ("warm centre", "sun", "hub"),
    ("warm center", "sun", "hub"), ("tropical hub", "sun", "hub"),
    ("icy hub", "sun", "rim"), ("frozen hub", "sun", "rim"), ("cold hub", "sun", "rim"),
    ("warm rim", "sun", "rim"), ("hot rim", "sun", "rim"), ("tropical rim", "sun", "rim"),
    ("warm middle", "warm", "middle"), ("warm ring", "warm", "middle"),
    ("warm belt", "warm", "middle"),
    ("cold ring", "cold", "middle"), ("cold band", "cold", "middle"),
    ("cold belt", "cold", "middle"), ("icy ring", "cold", "middle"),
    ("frozen ring", "cold", "middle"),
    ("flips it like a coin", "light", "flip"), ("flipped it like a coin", "light", "flip"),
    ("flips like a coin", "light", "flip"), ("flipped like a coin", "light", "flip"),
    ("flip like a coin", "light", "flip"), ("coin-flip", "light", "flip"),
    ("coin flip", "light", "flip"), ("sun circles the edge", "light", "edge"),
    ("two-sided", "faces", "two"), ("two sided", "faces", "two"),
    ("both sides", "faces", "two"), ("backside", "faces", "two"),
    ("not knowing the other exists", "unaware", "yes"), ("don't know each other", "unaware", "yes"),
    ("do not know each other", "unaware", "yes"), ("unaware of each other", "unaware", "yes"),
    ("every climate", "span", "wide"), ("all climates", "span", "wide"),
    ("one climate", "span", "narrow"), ("single climate", "span", "narrow"),
)
#: What each reading says on the sheet.
WORD_SAYS = {
    ("sun", "hub"): "The sun stands over the hub",
    ("sun", "rim"): "The sun circles over the rim",
    ("edge", "falls"): "The sea falls over the Edge",
    ("edge", "ice"): "A wall of ice at the Edge",
    ("span", "wide"): "A wide span of climates",
    ("span", "narrow"): "A narrow span of climates",
    ("warm", "middle"): "A warm ring halfway out",
    ("cold", "middle"): "A cold ring halfway out",
    ("faces", "two"): "A two-sided disc",
    ("unaware", "yes"): "The two sides do not know each other",
    ("light", "flip"): "A coin-flip lights each face in turn",
    ("light", "edge"): "A sun circling the rim lights both faces",
}


def read_words(text: Any) -> Dict[str, Any]:
    """The disc settings an author's words choose, and what each was read
    as: ``{"settings": {...}, "asks": [{"kind", "value", "says", "words"}]}``.
    The first phrase in the text wins a setting."""
    import re
    lowered = " " + re.sub(r"\s+", " ", str(text or "").lower()) + " "
    found: Dict[str, Tuple[int, str, str]] = {}
    taken = []
    for phrase, kind, value in DISC_WORDS:
        for match in re.finditer(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", lowered):
            span = (match.start(), match.end())
            if any(a < span[1] and span[0] < b for a, b in taken):
                continue
            taken.append(span)
            if kind not in found or span[0] < found[kind][0]:
                found[kind] = (span[0], value, phrase)
    settings = {kind: value for kind, (_at, value, _phrase) in found.items()}
    asks = [{"kind": kind, "value": value, "says": WORD_SAYS.get((kind, value), value),
             "words": phrase}
            for kind, (_at, value, phrase) in sorted(found.items(), key=lambda kv: kv[1][0])]
    return {"settings": settings, "asks": asks}


# ---------------------------------------------------------------------------
# A built disc
# ---------------------------------------------------------------------------

_CACHE: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}


def disc_of(world_dir: str) -> Optional[Dict[str, Any]]:
    """A world's disc settings, or ``None`` for a world that is not a disc
    (read from its manifest, kept while the manifest is unchanged)."""
    from .manifest import load_manifest, manifest_path
    from .region_worlds import MANIFEST_KEY
    path = manifest_path(world_dir)
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return None
    cached = _CACHE.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    disc = record.get("disc") if isinstance(record, Mapping) else None
    out = dict(disc) if isinstance(disc, Mapping) else None
    if out is not None:
        out["region"] = record.get("region")
        if record.get("back_region"):
            out["back_region"] = record.get("back_region")
    _CACHE[path] = (stamp, out)
    return out


def disc_for_region(world_dir: str, rid: str) -> Optional[Dict[str, Any]]:
    """The disc a region map draws, when it is a disc world's own region."""
    disc = disc_of(world_dir)
    if disc is None:
        return None
    from . import region_maps as rm
    if rm.region_id(rm.clean_extent(extent(disc))) == rid:
        return dict(disc, face="front") if two_sided(disc) else disc
    if two_sided(disc) and rm.region_id(rm.clean_extent(extent(disc, "back"))) == rid:
        return dict(disc, face="back")
    return None


def face_region(disc: Mapping[str, Any], face: str) -> Optional[str]:
    """The region id of a disc's face (its back only on a two-sided disc)."""
    if face == "back":
        return disc.get("back_region") if two_sided(disc) else None
    return disc.get("region")


#: The disc's own maps read once per build (:func:`disc_map`).
_MAPS: Dict[Tuple[str, ...], Tuple[float, Dict[str, Any]]] = {}
MAPS_KEPT = 4


def disc_map(world_dir: str, names) -> Optional[Dict[str, Any]]:
    """The disc's own map, as the Labs read it: its region's first step,
    whole (the detail its climate and water are simulated at, finer than
    the hidden globe's), with fields ``names``, its cell size, each cell's
    place on the plane (km right of the hub and toward the top) and which
    cells are inside the rim. None for a world that is not a disc, or a disc
    whose map is not built yet; read again when its build changes."""
    disc = disc_of(world_dir)
    if disc is None or not disc.get("region"):
        return None
    from . import region_generation as rg
    from . import region_maps as rm
    rid = str(disc["region"])
    level = saved_level(world_dir)
    record = rg.build_path(world_dir, rid, level)
    try:
        stamp = os.path.getmtime(record)
        spec = rm.read_spec(world_dir, rid)
    except (OSError, ValueError, KeyError):
        return None
    names = tuple(sorted(set(names)))
    key = (os.path.realpath(world_dir), rid, level, *names)
    cached = _MAPS.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    plan = rm.plan_level(world_dir, spec, level)
    if rg.level_status(world_dir, spec, level, plan=plan)["status"] != "generated":
        return None
    sf = plan["steps"][0]
    frame = sf.frame
    fields = rg.level_fields(world_dir, rid, level, names, step=0, plan=plan)
    x = frame.x_min_km + (np.arange(frame.w) + 0.5) * frame.cell_km
    y = frame.y_max_km - (np.arange(frame.h) + 0.5) * frame.cell_km
    inside = np.hypot(x[None, :], y[:, None]) <= float(disc["rim_km"])
    out = {"fields": fields, "cell_km": float(frame.cell_km), "x_km": x, "y_km": y,
           "inside": inside, "region": rid, "level": level, "disc": disc}
    # A few reads kept (each Lab reads a few names), the oldest let go.
    while len(_MAPS) >= MAPS_KEPT:
        del _MAPS[next(iter(_MAPS))]
    _MAPS[key] = (stamp, out)
    return out


def disc_cell(world_dir: str, lat, lon) -> Optional[Dict[str, Any]]:
    """What a disc's own map holds at a point given in its hidden globe's
    degrees: the finest built cell there (world/region_views.py
    ``read_cell``: its height, climate, Köppen class and ground) with its
    place from the hub. None for a world that is not a disc, a disc whose
    map is not built, or a point past the rim."""
    disc = disc_of(world_dir)
    if disc is None or not disc.get("region"):
        return None
    from . import region_views as rv
    rid = str(disc["region"])
    if two_sided(disc) and float(lat) < 0.0:
        if not disc.get("back_region"):
            return None
        rid = str(disc["back_region"])
    level = saved_level(world_dir)
    x, y = plane_km(disc, float(lat), float(lon))
    x, y = float(x), float(y)
    if math.hypot(x, y) > float(disc["rim_km"]):
        return None
    try:
        plan, _record = rv._plan(world_dir, rid, level)
        frame = plan["steps"][-1].frame
        fx = (x - frame.x_min_km) / (frame.w * frame.cell_km)
        fy = (frame.y_max_km - y) / (frame.h * frame.cell_km)
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            return None
        return rv.read_cell(world_dir, rid, level, fx, fy)
    except (OSError, ValueError, KeyError, LookupError):
        return None


def hub_reading(x_km, y_km, face: Optional[str] = None) -> Dict[str, Any]:
    """A plane point's distance from the hub, km, and its bearing, degrees
    clockwise from the top of the map; on a two-sided disc, its ``face``."""
    x, y = float(x_km), float(y_km)
    out: Dict[str, Any] = {"distance_km": round(math.hypot(x, y), 1),
                           "bearing_deg": round(math.degrees(math.atan2(x, y)) % 360.0, 1)}
    if face:
        out["face"] = face
    return out


def face_of(disc: Mapping[str, Any], lat) -> Optional[str]:
    """Which face a point of its hidden globe lies on: ``front`` or
    ``back`` on a two-sided disc (the back south of the equator), else
    None."""
    if not two_sided(disc):
        return None
    return "back" if float(lat) < 0.0 else "front"


def plane_km(disc: Mapping[str, Any], lat, lon) -> Tuple[np.ndarray, np.ndarray]:
    """Where its hidden globe's ``lat`` and ``lon`` lie on the disc: km to
    the right of the hub and toward the top of the map, on the plane its
    region is drawn on (the equal-area plane centred on the globe's pole).
    On a two-sided disc a point south of the equator is on the back's own
    plane (world/disc_faces.py)."""
    if two_sided(disc):
        return disc_shape.plane_xy(lat, lon, float(disc["globe_radius_km"]))
    from .frames import LAEAFrame
    frame = LAEAFrame(90.0, 0.0, 1.0, 1, 1, float(disc["globe_radius_km"]))
    x, y = frame.forward_km(np.asarray(lat, dtype=float), np.asarray(lon, dtype=float))
    return np.asarray(x, dtype=float), np.asarray(y, dtype=float)


def hub_of(disc: Mapping[str, Any], lat, lon) -> Dict[str, Any]:
    """A place given in its hidden globe's degrees, as the disc reads it:
    its distance from the hub and its bearing (:func:`hub_reading`), and on
    a two-sided disc its face."""
    x, y = plane_km(disc, float(lat), float(lon))
    return hub_reading(float(x), float(y), face_of(disc, lat))


def edge_paint(rgb: np.ndarray, x_km, y_km, disc: Mapping[str, Any],
               km_per_px: float) -> np.ndarray:
    """``rgb`` (rows, cols, 3) with the Edge drawn on it: pixels at plane
    points ``x_km`` and ``y_km`` (broadcast to its rows and columns) past
    the rim are the dark beyond, and a band at the rim is the sea falling
    over it or a wall of ice, as the disc's ``edge`` says. ``km_per_px``
    keeps the band visible at every zoom."""
    rim = float(disc["rim_km"])
    r = np.hypot(np.asarray(x_km, dtype=float), np.asarray(y_km, dtype=float))
    r = np.broadcast_to(r, rgb.shape[:2])
    band = max(rim * EDGE_BAND_SHARE, EDGE_BAND_MIN_PX * float(km_per_px))
    out = np.asarray(rgb, dtype=float).copy()
    if disc.get("edge") == "ice":
        # A wall of ice standing on the rim: lit on its inner face, shadowed
        # on its outer, then the dark.
        t = np.clip((r - (rim - 0.5 * band)) / band, 0.0, 1.0)[..., None]
        wall = ICE_RGB * (1.0 - t) + ICE_SHADOW_RGB * t
        on_wall = ((r >= rim - 0.5 * band) & (r <= rim + 0.5 * band))[..., None]
        out = np.where(on_wall, wall, out)
        past = (r > rim + 0.5 * band)[..., None]
    else:
        # The rim sea whitening as it nears the lip, the falls, then mist
        # thinning into the dark.
        near = np.clip((r - (rim - band)) / band, 0.0, 1.0)[..., None]
        inside = (r <= rim)[..., None]
        out = np.where(inside, out * (1.0 - 0.75 * near) + FOAM_RGB * 0.75 * near, out)
        t = np.clip((r - rim) / band, 0.0, 1.0)[..., None]
        falls = FOAM_RGB * (1.0 - t) + MIST_RGB * t
        out = np.where(((r > rim) & (r <= rim + band))[..., None], falls, out)
        fade = np.clip((r - rim - band) / band, 0.0, 1.0)[..., None]
        past = (r > rim + band)[..., None]
        beyond = MIST_RGB * (1.0 - fade) * 0.35 + VOID_RGB * (1.0 - (1.0 - fade) * 0.35)
        out = np.where(past, beyond, out)
        return out
    return np.where(past, VOID_RGB, out)


def outside(x_km, y_km, disc: Mapping[str, Any]) -> np.ndarray:
    """Plane points past the rim: the Edge and the dark beyond, never land."""
    return np.hypot(np.asarray(x_km, dtype=float), np.asarray(y_km, dtype=float)) \
        > float(disc["rim_km"])


def past_rim(frame, disc: Mapping[str, Any]) -> np.ndarray:
    """Which cells of a face's ``frame`` lie past the rim."""
    x = frame.x_min_km + (np.arange(frame.w) + 0.5) * frame.cell_km
    y = frame.y_max_km - (np.arange(frame.h) + 0.5) * frame.cell_km
    return outside(x[None, :], y[:, None], disc)


def lowered_past_rim(elevation: np.ndarray, past: np.ndarray) -> np.ndarray:
    """A face's heights with everything ``past`` its rim at the lowest height
    of the disc. Its hidden globe has ground there, a disc has none."""
    elevation = np.asarray(elevation)
    if not past.any() or past.all():
        return elevation
    return np.where(past, np.nanmin(elevation[~past]), elevation).astype(elevation.dtype, copy=False)


def saved_level(world_dir: str) -> str:
    """The detail level a disc world's own map was built at."""
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    return str(((load_manifest(world_dir) or {}).get(MANIFEST_KEY) or {}).get("level") or "standard")


#: What a heightmap calls a disc's plane in its text (world/heightmap.py);
#: an import lays such a sheet back on a disc (world/shape_import.py).
PLANE_PROJECTION = "disc_plane"


def _whole_ground(world_dir: str, disc: Mapping[str, Any], most_cells: int):
    """Each face's region, plan and finest step no wider than ``most_cells``
    with the faces side by side, for a heightmap; the level they are at."""
    from . import region_generation as rg
    from . import region_maps as rm
    from .ui_text import Text
    faces = ("front", "back") if two_sided(disc) else ("front",)
    level = saved_level(world_dir)
    found = []
    for face in faces:
        rid = face_region(disc, face)
        try:
            spec = rm.read_spec(world_dir, str(rid))
            plan = rm.plan_level(world_dir, spec, level)
            ready = rg.level_status(world_dir, spec, level, plan=plan)["status"] == "generated"
        except (OSError, ValueError, KeyError):
            ready = False
        if not rid or not ready:
            raise FileNotFoundError(Text("This disc's own map is not built yet."))
        steps = plan["steps"]
        found.append((rid, plan, next((s for s in reversed(steps)
                                       if s.frame.w * len(faces) <= most_cells and s.frame.h <= most_cells),
                                      steps[0])))
    return found, level


def ground_heights(world_dir: str, disc: Mapping[str, Any], most_cells: int
                   ) -> Tuple[np.ndarray, Dict[str, Any]]:
    """A disc world's whole ground and what a heightmap says of it: one
    square with the hub in the middle, a little wider than the rim, or a
    two-sided disc's front with its back on the right, as an import reads
    them. Past the rim is the lowest height. No side is over ``most_cells``."""
    from . import region_generation as rg
    found, level = _whole_ground(world_dir, disc, most_cells)
    parts, frame = [], None
    for rid, plan, sf in found:
        frame = sf.frame
        heights = rg.level_fields(world_dir, rid, level, ["elevation"], step=sf.step,
                                  plan=plan)["elevation"]
        parts.append(lowered_past_rim(heights, past_rim(frame, disc)))
    if len(parts) > 1:
        low = min(float(part.min()) for part in parts)
        past = past_rim(frame, disc)
        parts = [np.where(past, low, part).astype(part.dtype) for part in parts]
    return np.concatenate(parts, axis=1), {**plane_facts(disc, frame, len(parts)), "detail": level}


def ground_lakes(world_dir: str, disc: Mapping[str, Any], most_cells: int
                 ) -> Tuple[np.ndarray, np.ndarray]:
    """The lakes of that same ground, cell for cell: each one's level (NaN
    where there is none) and whether it is fresh (world/held_lakes.py)."""
    from . import region_generation as rg
    from .continent_hydrology import lake_levels
    from .held_lakes import saved_fresh
    found, level = _whole_ground(world_dir, disc, most_cells)
    levels, fresh = [], []
    for rid, plan, sf in found:
        fields = rg.level_fields(world_dir, rid, level,
                                 ["land", "elevation", "lake", "lake_id", "lake_depth_m", "lake_regime_id"],
                                 step=sf.step, plan=plan)
        past = past_rim(sf.frame, disc)
        levels.append(np.where(past, np.nan, lake_levels(fields)).astype(np.float32))
        fresh.append(saved_fresh(fields) & ~past)
    return np.concatenate(levels, axis=1), np.concatenate(fresh, axis=1)


def plane_facts(disc: Mapping[str, Any], frame, faces: int = 1) -> Dict[str, Any]:
    """What a heightmap of a disc says about its ground (its PNG text)."""
    return {"projection": PLANE_PROJECTION, "cell_m": round(frame.cell_km * 1000.0, 3),
            "width_km": round(frame.w * frame.cell_km * faces, 3),
            "height_km": round(frame.h * frame.cell_km, 3),
            "diameter_km": float(disc["diameter_km"]), "rim_deg": float(disc["rim_deg"]),
            "faces": faces, "past_the_rim": "the lowest grey"}


# ---------------------------------------------------------------------------
# The disc's features, in km from its hub
# ---------------------------------------------------------------------------

#: How a disc's GeoJSON says where its coordinates are: a disc is flat, so
#: they are km on it, never its hidden globe's degrees.
PLANE_CRS = {
    "name": "CartoVox disc plane",
    "units": "km",
    "origin": "the hub, the disc's centre",
    "x": "km toward the right of the map",
    "y": "km toward the top of the map",
    "note": ("A disc world is flat: these coordinates are kilometres on the disc "
             "from its hub, not longitude and latitude. Open them in a GIS as a "
             "plain projected plane in km (or scale by 1000 for metres)."),
}
#: Points round the rim's circle.
RIM_POINTS = 360


def geojson(world_dir: str, face: str = "front") -> Dict[str, Any]:
    """A disc world's features as GeoJSON on the disc's own plane (km from
    the hub, :data:`PLANE_CRS`): its rim, divisions, places, roads,
    rivers and the author's own regions, each place with its distance from
    the hub and its bearing. A two-sided disc's ``face`` (front or back) is
    exported on its own, every feature tagged with it.
    Raises ``FileNotFoundError`` for a world that is not a disc or whose
    region is not built, and the peoples' own errors when they are not
    settled."""
    from . import region_peoples as rp
    from .region_generation import reaches_path
    from .region_views import _plan
    from .region_worlds import home
    disc = disc_of(world_dir)
    if disc is None:
        raise FileNotFoundError("This world is not a disc")
    record = home(world_dir)
    rid, level = str(record["region"]), str(record.get("level") or "standard")
    sided = two_sided(disc)
    if face == "back":
        if not sided or not record.get("back_region"):
            raise FileNotFoundError("This disc has no back")
        rid = str(record["back_region"])
    plan, _built = _plan(world_dir, rid, level)
    finest = plan["steps"][-1].frame
    width_km, height_km = finest.cell_km * finest.w, finest.cell_km * finest.h

    def km(point):
        return [round(finest.x_min_km + float(point[0]) * width_km, 3),
                round(finest.y_max_km - float(point[1]) * height_km, 3)]

    def ring(points):
        out = [km(p) for p in points]
        return out + out[:1] if out and out[0] != out[-1] else out

    rim = float(disc["rim_km"])
    turn = np.linspace(0.0, 2.0 * math.pi, RIM_POINTS + 1)
    features = [{
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [
            [round(rim * math.sin(a), 3), round(rim * math.cos(a), 3)] for a in turn]},
        "properties": {"kind": "rim", "name": "The Edge", "radius_km": rim,
                       "edge": disc.get("edge")},
    }]
    peoples = rp.read(world_dir, rid, level)
    for division in peoples["divisions"]:
        rings = [ring(r) for r in division.get("outline") or [] if len(r) >= 3]
        if not rings:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "MultiPolygon", "coordinates": [[r] for r in rings]},
            "properties": {"kind": "division", "id": division["id"], "name": division["name"],
                           "term": division.get("term"), "area_km2": division.get("area_km2"),
                           "seat": division.get("seat_name")},
        })
    for place in peoples["places"]:
        x, y = km(place["at"])
        realm = place.get("realm") if isinstance(place.get("realm"), Mapping) else {}
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [x, y]},
            "properties": {"kind": "place", "id": place["id"], "name": place["name"],
                           "class": place["class"], "population": place.get("population"),
                           "realm": realm.get("name"), "port": bool(place.get("port")),
                           **hub_reading(x, y)},
        })
    for road in peoples["roads"]:
        path = road.get("path") or []
        if len(path) < 2:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [km(p) for p in path]},
            "properties": {"kind": "road", "id": road["id"], "rank": road.get("rank"),
                           "length_km": road.get("length_km")},
        })
    path = reaches_path(world_dir, rid, level, len(plan["steps"]) - 1)
    if os.path.isfile(path):
        with np.load(path, allow_pickle=False) as data:
            points = np.asarray(data["points_km"], dtype=float)
            starts, counts = data["reach_start"], data["reach_count"]
            orders, flows = data["reach_order"], data["reach_discharge_m3s"]
        for start, count, order, flow in zip(starts.tolist(), counts.tolist(),
                                             orders.tolist(), flows.tolist()):
            if count < 2:
                continue
            line = np.round(points[start:start + count], 3).tolist()
            features.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": line},
                "properties": {"kind": "river", "stream_order": int(order),
                               "discharge_m3s": round(float(flow), 2)},
            })
    # The author's own regions, on the disc's plane (world/own_region_maps.py).
    from .own_region_maps import disc_features
    features.extend(disc_features(world_dir, rid, level))
    crs = dict(PLANE_CRS, rim_km=rim)
    if sided:
        # Each face's file says which face it is, and how it lines up with
        # the other through the disc (world/disc_faces.py).
        for feature in features:
            feature["properties"]["face"] = face
        crs.update(face=face, behind=("the point behind (x, y) on the other face is "
                                      "(-x, y) on that face's own plane"))
    return {"type": "FeatureCollection", "name": peoples.get("name") or "Disc world",
            "coordinate_system": crs, "features": features}


# ---------------------------------------------------------------------------
# The disc on its globe, before it is built
# ---------------------------------------------------------------------------

def _globe_radius(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return float(config.get("radius_km") or 6100.0)


def _face_preview(fields: Mapping[str, np.ndarray], disc: Mapping[str, Any], radius: float,
                  face: str = "front") -> str:
    """A face of the disc on its built globe, as a JPEG data URL: the
    globe's ground laid flat on the face's plane, the Edge drawn."""
    from PIL import Image
    from .continent_views import hill_shade, signed_height
    from .map_appearance import land_ramp, ramp, ramp_stops
    from .region_worlds import inverse_laea, sample_global
    rim = float(disc["rim_km"])
    half = rim * FRAME_PAST_RIM
    pixels = PREVIEW_PIXELS
    t = ((np.arange(pixels) + 0.5) / pixels - 0.5) * 2.0 * half
    gx, gy = np.meshgrid(t, -t)
    lat0, lon0 = disc_shape.FACE_CENTRES[face]
    lat, lon = inverse_laea(lat0, lon0, gx, gy, radius)
    signed = sample_global(signed_height(fields["elevation"], fields["land"] > 0.5), lat, lon)
    on_disc = np.hypot(gx, gy) <= rim
    land = (signed > 0) & on_disc
    shade = hill_shade(signed, 2.0 * half / pixels)
    land_stops, sea_stops = ramp_stops("natural")
    rgb = np.where(land[..., None], land_ramp(signed, land_stops),
                   ramp(np.minimum(signed, 0.0), sea_stops))
    rgb = rgb * np.where(land[..., None], (0.62 + 0.5 * shade)[..., None],
                         (0.85 + 0.25 * shade)[..., None])
    rgb = edge_paint(rgb, gx, gy, disc, 2.0 * half / pixels)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _face_facts(fields: Mapping[str, np.ndarray], disc: Mapping[str, Any], radius: float,
                face: str = "front") -> Dict[str, Any]:
    """What a face holds, read on the globe's own cells inside its rim: its
    land, the hub's and the rim's temperature, rain and highest ground."""
    from .region_worlds import forward_laea
    rim = float(disc["rim_km"])
    height, width = fields["land"].shape
    lats = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lons = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    la, lo = np.meshgrid(lats, lons, indexing="ij")
    lat0, lon0 = disc_shape.FACE_CENTRES[face]
    x, y = forward_laea(lat0, lon0, la, lo, radius)
    r = np.hypot(x, y)
    area = np.cos(np.deg2rad(la))
    on_face = (la < 0.0) if face == "back" else (la >= 0.0)
    disc_cells = (r <= rim) & on_face
    land_cells = disc_cells & (fields["land"] > 0.5)
    land_area = float((area * land_cells).sum())
    share = land_area / max(float((area * disc_cells).sum()), 1e-9)

    def mean(name, where):
        weight = area * where
        return float((fields[name] * weight).sum() / max(float(weight.sum()), 1e-9))

    hub_ring = disc_cells & (r <= 0.15 * rim)
    rim_ring = disc_cells & (r >= 0.85 * rim)
    highest = float(fields["elevation"][land_cells].max()) if land_cells.any() else 0.0
    return {"land_share": round(share, 3),
            "temperature_c": round(mean("temp_annual", land_cells), 1) if land_cells.any() else None,
            "hub_temperature_c": round(mean("temp_annual", hub_ring), 1),
            "rim_temperature_c": round(mean("temp_annual", rim_ring), 1),
            "precipitation_mm": round(mean("precip_annual", land_cells)) if land_cells.any() else 0,
            "highest_m": round(highest)}


def candidate(world_dir: str, disc: Mapping[str, Any]) -> Dict[str, Any]:
    """The disc on its built globe: one candidate, the cap round the pole,
    with a picture of it (the globe's ground laid flat, the Edge drawn) and
    what it holds: its land, the hub's and the rim's temperature, rain and
    its highest ground. A two-sided disc's candidate shows its back too
    (``back``: its picture and what it holds)."""
    from .region_worlds import read_host
    fields = read_host(world_dir)
    radius = _globe_radius(world_dir)
    out = {"lat": 90.0, "lon": 0.0, "rank": 1, "preview": _face_preview(fields, disc, radius),
           **_face_facts(fields, disc, radius), "meets": {}}
    if two_sided(disc):
        out["back"] = {"preview": _face_preview(fields, disc, radius, "back"),
                       **_face_facts(fields, disc, radius, "back")}
    return out


# ---------------------------------------------------------------------------
# A two-sided disc's faces together
# ---------------------------------------------------------------------------

#: The views of both faces at once: side by side, and the rim unrolled.
FACE_VIEWS = ("both", "rim")
#: The rim strip shows each face's margin from this share of the rim's
#: radius out to the rim.
RIM_STRIP_FROM = 0.7
#: The Edge drawn between the two margins, as a share of the strip's height.
RIM_STRIP_EDGE = 0.06
FACES_GAP_PX = 12


def _face_pixels(world_dir: str, rid: str, level: str, size: int):
    """A face's region in natural colour as an RGBA array, and its frame."""
    from PIL import Image
    from . import region_maps as rm
    from .region_views import render_picture
    from .region_worlds import CARD_VIEW
    frame = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)["steps"][-1].frame
    body = render_picture(world_dir, rid, level, size, size, view=CARD_VIEW)
    image = Image.open(io.BytesIO(body)).convert("RGBA")
    return np.asarray(image), frame


def _sample(pixels: np.ndarray, frame, x_km, y_km) -> np.ndarray:
    """``pixels`` (a picture of ``frame`` whole) at plane points, nearest."""
    height, width = pixels.shape[:2]
    across = frame.w * frame.cell_km
    down = frame.h * frame.cell_km
    col = np.clip(((np.asarray(x_km) - frame.x_min_km) / across * width).astype(int), 0, width - 1)
    row = np.clip(((frame.y_max_km - np.asarray(y_km)) / down * height).astype(int), 0, height - 1)
    return pixels[row, col]


def faces_picture(world_dir: str, view: str = "both", size: int = 640) -> bytes:
    """Both faces of a built two-sided disc in one PNG (world/disc_faces.py).

    * ``both``: the front and, to its right, the back as seen standing on
      it, so the front's right-hand rim meets the back's left-hand rim:
      the disc turned over about its up-down line.
    * ``rim``: the Edge unrolled. Round the disc runs left to right (by its
      hidden globe's longitude, the front's bottom at the middle); the
      front's margin above the Edge, the hub's way up, and the back's below
      it, the hub's way down, each column the same place round the rim on
      both faces, so a sea or a coast that runs over the Edge lines up.

    Raises ``FileNotFoundError`` for a world that is not a two-sided disc
    or whose faces are not both built, ``ValueError`` for another view."""
    from PIL import Image
    if view not in FACE_VIEWS:
        raise ValueError("Choose both faces side by side or the rim strip")
    disc = disc_of(world_dir)
    if not two_sided(disc) or not disc.get("back_region"):
        raise FileNotFoundError("This disc has no back")
    level = saved_level(world_dir)
    size = int(min(max(int(size), 128), 1600))
    front, front_frame = _face_pixels(world_dir, str(disc["region"]), level, size)
    back, back_frame = _face_pixels(world_dir, str(disc["back_region"]), level, size)
    void = np.array([*VOID_RGB.astype(np.uint8), 255], dtype=np.uint8)
    if view == "both":
        out = np.zeros((size, 2 * size + FACES_GAP_PX, 4), dtype=np.uint8)
        out[:, :size] = front
        out[:, size + FACES_GAP_PX:] = back
    else:
        rim = float(disc["rim_km"])
        width = 2 * size
        band = size // 2
        edge = max(4, int(round(RIM_STRIP_EDGE * 2 * band)))
        # Longitude across, -180 at the left; the front's bottom (0) at the
        # middle.
        lon = np.radians(-180.0 + (np.arange(width) + 0.5) * 360.0 / width)
        # Rows of each margin, from its inner edge to the rim.
        t = (np.arange(band) + 0.5) / band
        radius = rim * (RIM_STRIP_FROM + (1.0 - RIM_STRIP_FROM) * t)
        # The front: a rim point at longitude L is (r sin L, -r cos L);
        # its margin runs from the inner edge (top) down to the rim.
        fx = radius[:, None] * np.sin(lon)[None, :]
        fy = -radius[:, None] * np.cos(lon)[None, :]
        top = _sample(front, front_frame, fx, fy)
        # The back, on its own plane: (-r sin L, -r cos L), the rim at the
        # top of its margin and the inner edge at the bottom.
        bx = -radius[::-1, None] * np.sin(lon)[None, :]
        by = -radius[::-1, None] * np.cos(lon)[None, :]
        bottom = _sample(back, back_frame, bx, by)
        middle = np.zeros((edge, width, 4), dtype=np.uint8)
        shade = np.linspace(0.0, 1.0, edge)[:, None, None]
        tone = FOAM_RGB if disc.get("edge") != "ice" else ICE_RGB
        middle[..., :3] = (tone * (1.0 - np.abs(shade - 0.5)) + VOID_RGB * np.abs(shade - 0.5)
                           ).astype(np.uint8)
        middle[..., 3] = 255
        out = np.concatenate([top, middle, bottom], axis=0)
        # Past the rim on either side of a face is the dark, never
        # transparent, in a strip.
        clear = out[..., 3] == 0
        out[clear] = void
    buffer = io.BytesIO()
    Image.fromarray(out, "RGBA").save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
