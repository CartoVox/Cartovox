"""The seasons an author chooses, on any world: no summers, no winters, or
seasons gentler or stronger than the sun makes them.

Two settings hold the choice:

* ``season_strength``: how much of its yearly temperature swing every place
  keeps. 1 is the swing the climate solves, 0 the same warmth all year.
* ``season_hold``: which part of its year a place stays at as the swing
  shrinks: its yearly mean, its coldest month (``winter``: summer never
  comes) or its warmest (``summer``: winter never comes).

A month's temperature T becomes ``A + strength x (T - A)``, A being the held
part of the place's own year. The whole-world warming or cooling beside it is
the setting that always did that (``atmospheric_greenhouse_c``).

**The days are left alone.** Only warmth changes: the sun still climbs and
sinks with the axial tilt, so a Denmark without summers has long light nights
in June and short dark days in December, both cold. An author who wants equal
days as well sets the axial tilt to 0, as ever.

The climate applies the choice where every seasonal swing passes
(``Climate._kept_swing``), so ice, rain, rivers, biomes, farming and peoples
follow from it. Observed Earth's measured months and a flat world's solved
months take :func:`held_months`.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

from .ui_text import Text

HOLDS = ("year", "winter", "summer")

#: The ready-made choices: strength and the part of the year held. A held
#: season keeps a fifth of the swing, so the year still turns a little: in a
#: Copenhagen held at its winter the warmest month is about 4 °C.
PRESETS: Dict[str, Tuple[float, str]] = {
    "earth": (1.0, "year"),
    "no_summer": (0.2, "winter"),
    "no_winter": (0.2, "summer"),
    "gentle": (0.5, "year"),
    "strong": (1.3, "year"),
    "none": (0.0, "year"),
}

LABELS = {
    "earth": Text("As on Earth"),
    "no_summer": Text("No summers"),
    "no_winter": Text("No winters"),
    "gentle": Text("Gentle seasons"),
    "strong": Text("Strong seasons"),
    "none": Text("No seasons"),
    "own": Text("Your own"),
}

#: A month warmer than this grows trees and grain (the Köppen line of the
#: polar climates); warmer than 0 °C melts the winter's snow.
TREE_MONTH_C = 10.0
THAW_MONTH_C = 0.0


def choice(source: Any) -> Tuple[float, str]:
    """``(strength, hold)`` of a config or a saved settings record."""
    cfg = SimpleNamespace(**source) if isinstance(source, Mapping) else source
    strength = getattr(cfg, "season_strength", None)
    hold = str(getattr(cfg, "season_hold", None) or "year")
    return 1.0 if strength is None else float(strength), hold if hold in HOLDS else "year"


def changed(source: Any) -> bool:
    """Whether the author's seasons differ from the ones the sun makes. At
    full strength the held part of the year changes nothing."""
    return choice(source)[0] != 1.0


def preset_of(source: Any) -> str:
    """The ready-made choice these settings are, or ``own``."""
    strength, hold = choice(source)
    if strength == 1.0:
        return "earth"
    return next((name for name, (s, h) in PRESETS.items()
                 if abs(s - strength) < 1e-9 and h == hold), "own")


def summerless(source: Any) -> bool:
    """Whether summer never comes: the year is held at its winter and keeps
    under half of its swing."""
    strength, hold = choice(source)
    return hold == "winter" and strength < 0.5


def winterless(source: Any) -> bool:
    strength, hold = choice(source)
    return hold == "summer" and strength < 0.5


def seasonless(source: Any) -> bool:
    """Whether the year has hardly any seasons at all, held at its mean."""
    strength, hold = choice(source)
    return hold == "year" and strength <= 0.15


def by_light(source: Any) -> bool:
    """Whether the year's seasons are told by its light alone, warmth staying
    near one part of the year: its quarters are then named for the days
    (:data:`LIGHT_SEASONS`), so no page speaks of a summer that never comes."""
    return summerless(source) or winterless(source) or seasonless(source)


#: The year's quarters in a world whose warmth hardly turns.
LIGHT_SEASONS = {
    "spring": Text("lengthening days"), "summer": Text("light season"),
    "autumn": Text("shortening days"), "winter": Text("dark season"),
}
#: The saved seasons (world/climate.py) as the calendar names them.
QUARTERS = {"midwinter": "winter", "spring": "spring", "midsummer": "summer", "autumn": "autumn"}


def settings(raw: Any) -> Dict[str, Any]:
    """The settings of an author's request: ``{"preset", "strength", "hold",
    "warmer_c"}``, any part left out as on Earth. Raises ``ValueError`` with
    plain words."""
    from .config import LIMITS

    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError(Text("Choose seasons from the list."))
    preset = raw.get("preset") or "earth"
    if not isinstance(preset, str) or (preset not in PRESETS and preset != "own"):
        raise ValueError(Text("Choose seasons from the list."))
    strength, hold = PRESETS.get(preset, PRESETS["earth"])
    if raw.get("hold") is not None:
        hold = raw["hold"]
        if hold not in HOLDS:
            raise ValueError(Text("Choose seasons from the list."))
    out: Dict[str, Any] = {}

    def number(name, low, high, words):
        value = raw.get(name)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not np.isfinite(value) or not low <= value <= high:
            raise ValueError(words)
        return float(value)

    given = number("strength", *LIMITS["season_strength"],
                   Text("Season strength must be between 0 and 200%."))
    strength = strength if given is None else given
    warmer = number("warmer_c", -30.0, 30.0,
                    Text("Warmer or colder must be between −30 and 30 °C."))
    if strength != 1.0:
        out["season_strength"] = strength
        if hold != "year":
            out["season_hold"] = hold
    if warmer:
        out["atmospheric_greenhouse_c"] = warmer
    return out


def anchor(monthly: np.ndarray, hold: str, weights=None) -> np.ndarray:
    """The held part of each place's year from its months (first axis)."""
    if hold == "winter":
        return monthly.min(axis=0)
    if hold == "summer":
        return monthly.max(axis=0)
    return np.average(monthly, axis=0, weights=weights)


def held_months(monthly: np.ndarray, source: Any, *, weights=None,
                warmer_c: float = 0.0) -> np.ndarray:
    """``monthly`` temperatures (months on the first axis) with the author's
    seasons; the same array when nothing changes."""
    strength, hold = choice(source)
    if strength != 1.0:
        at = anchor(monthly, hold, weights)
        monthly = at + strength * (monthly - at)
    return monthly + warmer_c if warmer_c else monthly


def held_rain(rain: np.ndarray, temperature: np.ndarray, source: Any, *,
              weights=None) -> np.ndarray:
    """The monthly ``rain`` of a place whose measured year is held. Each month
    moves toward the held season's rate as its temperature does: the rate of
    the three coldest or warmest months, or the year's own mean rate."""
    strength, hold = choice(source)
    if strength == 1.0:
        return rain
    months = rain.shape[0]
    weights = np.full(months, 1.0 / months) if weights is None else np.asarray(weights, float) / np.sum(weights)
    shape = (months,) + (1,) * (rain.ndim - 1)
    total = rain.sum(axis=0)
    if hold == "year":
        even = total * weights.reshape(shape)
    else:
        # The three months at the held end of the year, by temperature.
        order = np.argsort(temperature if hold == "winter" else -temperature, axis=0)[:3]
        rate = np.take_along_axis(rain / weights.reshape(shape), order, axis=0).mean(axis=0)
        even = rate * weights.reshape(shape)
    return np.maximum(even + strength * (rain - even), 0.0)


def outlook(coldest_c: float, warmest_c: float) -> Dict[str, Any]:
    """What a year from ``coldest_c`` to ``warmest_c`` means for the ground,
    in plain words: the warnings an author reads before building."""
    if warmest_c < THAW_MONTH_C:
        note = Text("Snow hardly melts here, so ice spreads over the land and little grows.")
        level = "ice"
    elif warmest_c < 5.0:
        note = Text("Too cold for trees or grain. People live by fishing, herding and trade.")
        level = "cold"
    elif warmest_c < TREE_MONTH_C:
        note = Text("Too cold for trees and most grain. Moss, grass and herds remain.")
        level = "tundra"
    elif coldest_c > 18.0:
        note = Text("Warm all year. Snow never falls.")
        level = "hot"
    elif coldest_c > 5.0:
        note = Text("Mild all year. Crops grow in every month.")
        level = "mild"
    else:
        note = Text("Trees and grain grow in the warm months.")
        level = "temperate"
    return {"level": level, "note": note}


#: What each choice does, for the line under the control.
MEANINGS = {
    "earth": Text("Each place keeps the seasons its sun gives it."),
    "no_summer": Text("Each place stays near its winter all year. The days still lengthen and shorten: "
                      "light nights in the summer months, dark days in the winter months."),
    "no_winter": Text("Each place stays near its summer all year. The days still lengthen and shorten."),
    "gentle": Text("Half the usual difference between summer and winter."),
    "strong": Text("Hotter summers and colder winters, by about a third."),
    "none": Text("Each place stays at its yearly average all year. The days still lengthen and shorten."),
    "own": Text("Summer and winter move toward or away from each place’s yearly average. "
                "The days still lengthen and shorten."),
}


def meaning(source: Any) -> Text:
    """What these seasons do, whatever the strength."""
    _strength, hold = choice(source)
    preset = preset_of(source)
    if preset == "own":
        preset = {"winter": "no_summer", "summer": "no_winter"}.get(hold, "own")
    return MEANINGS[preset]


ON_MEASURED = Text("They are laid on Earth's measured climate, so rain and warmth here are no longer today's.")


def record(source: Any) -> Optional[Dict[str, Any]]:
    """The author's seasons and warming as a world's build record tells them,
    or None for a world left as its sun makes it."""
    from .ui_text import messages

    read = (source.get if isinstance(source, Mapping)
            else lambda name, default=None: getattr(source, name, default))
    warmer = float(read("atmospheric_greenhouse_c", 0.0) or 0.0)
    real = str(read("real_earth", "") or "")
    if not changed(source) and not (real and warmer):
        return None
    out: Dict[str, Any] = {"label": LABELS[preset_of(source)], "meaning": meaning(source),
                           "strength": choice(source)[0], "hold": choice(source)[1], "warmer_c": warmer}
    if real == "observed":
        out["measured"] = ON_MEASURED
    out["i18n"] = messages(out, ("label", "meaning", "measured"))
    return out


def measured_preview(lat: float, lon: float, source: Any, *,
                     warmer_c: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Real Earth's months at a point, now and with the author's seasons,
    from the measured climate CartoVox carries; None far out at sea."""
    from .observed_earth import land_months

    months = land_months(lat, lon)
    if months is None:
        return None
    if warmer_c is None:
        warmer_c = float((source.get("atmospheric_greenhouse_c") if isinstance(source, Mapping)
                          else getattr(source, "atmospheric_greenhouse_c", 0.0)) or 0.0)
    held = held_months(months["temperature"], source, weights=months["days"], warmer_c=warmer_c)
    coldest, warmest = float(held.min()), float(held.max())
    seen = outlook(coldest, warmest)
    return {"lat": months["lat"], "lon": months["lon"],
            "earth": {"coldest_c": round(float(months["temperature"].min()), 1),
                      "warmest_c": round(float(months["temperature"].max()), 1)},
            "coldest_c": round(coldest, 1), "warmest_c": round(warmest, 1),
            "months_c": [round(float(t), 1) for t in held],
            "level": seen["level"], "note": seen["note"]}
