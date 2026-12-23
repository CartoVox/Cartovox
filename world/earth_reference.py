"""A generated Earth-like world set beside the real Earth.

The health report says whether a world is coherent with itself. This says how
far an Earth-like world sits from the planet it is modelled on, on four
figures any reader of a physical atlas knows: how much of the surface is
land, how high that land stands, where the rain falls by latitude, and how
much of the land is dry. A fantasy world is free to differ, so every row is
information, never a fault, and only a world whose planet is left as Earth's
is compared at all: another sun, tilt or atmosphere is meant to differ.

The reference values are round figures from standard global datasets, close
enough to tell a world that is like Earth from one that is not, and not meant
to grade one world against another.

* Land fraction and hypsometry: ETOPO1 (Amante & Eakins 2009, NOAA Technical
  Memorandum NESDIS NGDC-24), ice surface; the continental hypsometric curve
  as tabulated by Cogley (1985, Zeitschrift für Geomorphologie Suppl. 53).
  Land is 148.9 of 510.1 million km², 29.2%. About 30% of it stands above
  1 km, about 10% above 2 km, and about 0.5% above 5 km, nearly all of that
  in Tibet and the central Andes.
* Zonal rainfall: the GPCP monthly climatology (Adler et al. 2003, Journal of
  Hydrometeorology 4; version 2.3, Adler et al. 2018, Atmosphere 9). The
  annual zonal mean peaks within about 10° of the equator (the ITCZ, near
  5-7° N), falls to a minimum in each subtropical belt near 20-30°, and rises
  to a second maximum in the storm tracks near 40-60°, where it is wetter than
  the subtropical minimum on its own side.
* Dry land: about 20-30% of the land receives under 250 mm a year, the usual
  bound of arid ground, counting the polar deserts (Peel, Finlayson &
  McMahon 2007, Hydrology and Earth System Sciences 11, place about 30% of
  land in Köppen's arid B climates, about half of it desert).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from .ui_text import Figure, Joined, Text


#: Land as a share of the planet's surface (ETOPO1: 148.9 / 510.1 M km²).
LAND_FRACTION = 0.292

#: Share of land above each height, metres (ETOPO1 ice surface; Cogley 1985).
HYPSOMETRY = ((1000.0, 0.30), (2000.0, 0.10), (5000.0, 0.005))

#: Latitude bands, degrees from the equator, where GPCP's annual zonal mean
#: has its ITCZ maximum, its subtropical minima and its storm-track maxima.
ITCZ_BAND = (0.0, 10.0)
SUBTROPICAL_BAND = (20.0, 30.0)
MIDLATITUDE_BAND = (40.0, 60.0)

#: Annual rain under which land counts as dry, and the share of land that is
#: dry on Earth, polar deserts included.
DRY_RAIN_MM = 250.0
DRY_LAND_SHARE = (0.20, 0.30)

SYSTEM = "Compared with Earth"

#: How far outside an Earth band a feature may sit and still read as Earth's,
#: degrees: the bands are where Earth's features are, not hard edges.
BAND_SLACK_DEG = 5.0


#: What makes the planet Earth's rather than another: its body, sun, orbit,
#: day, moon, air, sea temperatures, water budget and relief. Every planet
#: profile other than Earth-like moves at least one of them
#: (``world.planet_classes``); solver settings and the land's arrangement are
#: left out, so a quick build or a Pangaea is still compared.
PLANET_FIELDS = (
    "radius_km", "gravity", "axial_tilt_deg", "day_length_hours",
    "year_length_days", "star_luminosity_solar", "star_mass_solar",
    "orbital_distance_au", "orbital_eccentricity", "surface_pressure_bar",
    "atmospheric_greenhouse_c", "moon_mass_lunar", "equator_sst_c",
    "polar_sst_c", "global_mean_precip_mm", "relief_scale",
)


def is_earthlike(cfg: Any) -> bool:
    """Whether the planet is left as Earth's (the Earth-like profile)."""
    from .config import CONFIG
    if cfg is None:
        return False
    expected = {}
    if getattr(cfg, "real_earth", ""):
        from .real_earth import PLANET
        expected = PLANET
    for field in PLANET_FIELDS:
        default = float(expected.get(field, getattr(CONFIG, field)))
        try:
            value = float(getattr(cfg, field, default))
        except (TypeError, ValueError):
            return False
        if not np.isclose(value, default, rtol=1e-6, atol=1e-9):
            return False
    return True


def _zonal_profile(lat_deg: np.ndarray, rain: np.ndarray,
                   weights: np.ndarray, band_deg: float = 5.0):
    """Area-weighted mean rain in latitude bands, centres and values."""
    edges = np.arange(-90.0, 90.0 + band_deg, band_deg)
    centres = 0.5 * (edges[:-1] + edges[1:])
    values = np.full(centres.shape, np.nan)
    for i, (low, high) in enumerate(zip(edges[:-1], edges[1:])):
        inside = (lat_deg >= low) & (lat_deg < high) if high < 90.0 else \
            (lat_deg >= low) & (lat_deg <= high)
        inside &= np.isfinite(rain)
        if inside.any():
            values[i] = float(np.average(rain[inside], weights=weights[inside]))
    return centres, values


def _extreme(centres, values, low, high, pick):
    """The latitude and value of the wettest or driest band in |lat| range."""
    inside = (np.abs(centres) >= low) & (np.abs(centres) <= high) & np.isfinite(values)
    if not inside.any():
        return None
    index = np.flatnonzero(inside)[int(pick(values[inside]))]
    return float(centres[index]), float(values[index])


def _storm_track(centres, values, sign):
    """The wettest local maximum between 30° and 70° on one side, if any."""
    best = None
    for i in range(1, len(centres) - 1):
        lat = centres[i] * sign
        if not 30.0 <= lat <= 70.0 or not np.isfinite(values[i - 1:i + 2]).all():
            continue
        if values[i] > values[i - 1] and values[i] > values[i + 1]:
            if best is None or values[i] > best[1]:
                best = (float(centres[i]), float(values[i]))
    return best


def zonal_rain_features(lat_deg: np.ndarray, rain: np.ndarray,
                        weights: np.ndarray) -> Dict[str, Any]:
    """Where the zonal-mean rain peaks and dips, per hemisphere.

    The ITCZ is the wettest 5° band within 20° of the equator. On each side
    the storm-track maximum is the wettest *local* maximum between 30° and
    70°, and the driest belt is the driest band between 10° and that maximum
    (or 40° when there is none). Reading them in that order finds a dry belt
    and a storm track wherever a world has put them, rather than wherever a
    fixed window happens to end, so a world whose rain simply falls away
    from the equator is reported as having no storm track at all.
    """
    centres, values = _zonal_profile(lat_deg, rain, weights)
    itcz = _extreme(centres, values, 0.0, 20.0, np.argmax)
    out: Dict[str, Any] = {
        "itcz_lat": None if itcz is None else round(itcz[0], 1),
        "itcz_mm": None if itcz is None else round(itcz[1], 1),
        "profile_lat": [round(float(c), 1) for c in centres],
        "profile_mm": [None if not np.isfinite(v) else round(float(v), 1) for v in values],
    }
    for name, sign in (("north", 1.0), ("south", -1.0)):
        side = centres * sign > 0
        mid = _storm_track(centres, values, sign)
        edge = 40.0 if mid is None else abs(mid[0]) - 2.5
        sub = _extreme(np.where(side, centres, np.nan), np.where(side, values, np.nan),
                       10.0, edge, np.argmin)
        out[f"subtropical_min_{name}_lat"] = None if sub is None else round(sub[0], 1)
        out[f"subtropical_min_{name}_mm"] = None if sub is None else round(sub[1], 1)
        out[f"midlatitude_max_{name}_lat"] = None if mid is None else round(mid[0], 1)
        out[f"midlatitude_max_{name}_mm"] = None if mid is None else round(mid[1], 1)
        out[f"storm_track_wetter_{name}"] = (
            None if sub is None or mid is None else bool(mid[1] > sub[1]))
    return out


def _in_band(lat: Optional[float], band) -> bool:
    return (lat is not None
            and band[0] - BAND_SLACK_DEG <= abs(lat) <= band[1] + BAND_SLACK_DEG)


def compare(grid: Any, arrays: Mapping[str, np.ndarray]) -> Dict[str, Any]:
    """The four comparisons as plain numbers, world beside Earth."""
    weights = np.asarray(grid.cell_area_km2, dtype=float)
    weights = np.broadcast_to(weights, (grid.h, grid.w))
    land = np.asarray(arrays["land"], dtype=bool)
    elevation = np.asarray(arrays["elevation"], dtype=float)
    total = float(weights.sum())
    land_area = float(weights[land].sum())
    result: Dict[str, Any] = {
        "land_fraction": land_area / total if total > 0 else 0.0,
        "earth_land_fraction": LAND_FRACTION,
    }
    if land_area > 0:
        result["land_above"] = {
            int(height): float(weights[land & (elevation > height)].sum() / land_area)
            for height, _share in HYPSOMETRY}
        result["earth_land_above"] = {int(h): s for h, s in HYPSOMETRY}
    rain = arrays.get("precip_annual")
    if rain is not None and np.asarray(rain).shape == land.shape:
        rain = np.asarray(rain, dtype=float)
        result["zonal_rain"] = zonal_rain_features(
            np.asarray(grid.lat2d_deg, dtype=float), rain, weights)
        usable = land & np.isfinite(rain)
        if usable.any():
            result["dry_land_share"] = float(
                weights[usable & (rain < DRY_RAIN_MM)].sum() / weights[usable].sum())
            result["earth_dry_land_share"] = list(DRY_LAND_SHARE)
    return result


def _percent(value: float) -> str:
    return f"{value:.1%}" if value < 0.1 else f"{value:.0%}"


def _lat(value: Optional[float]) -> str:
    if value is None:
        return Text("nowhere")
    return f"{abs(value):.0f}° {'N' if value >= 0 else 'S'}"


def report_rows(report: Any, grid: Any, arrays: Mapping[str, np.ndarray],
                cfg: Any) -> None:
    """Add the comparison to a health report as informational rows."""
    if not {"land", "elevation"} <= set(arrays) or not is_earthlike(cfg):
        return
    numbers = compare(grid, arrays)
    caveat = Text("Reference figures are rounded from global datasets; a fantasy "
                  "world is free to differ, so this is never counted against it.")
    if getattr(cfg, "real_earth", ""):
        from .real_earth import DOSSIER, OBSERVED_DOSSIER
        caveat = Text(OBSERVED_DOSSIER if cfg.real_earth == "observed" else DOSSIER)
        from .author_seasons import record
        author = record(cfg)
        if author:
            caveat = Joined((caveat, Text("The author changed its seasons or temperature: {seasons}.",
                                          seasons=author["label"])), " ")
    world_land = numbers["land_fraction"]
    report.add(
        "earth.land_fraction", SYSTEM, "info", Text("Land share of the surface"),
        Text("Land covers {world} of this world; Earth's land covers {earth}.",
             world=f"{world_land:.1%}", earth=f"{LAND_FRACTION:.1%}"),
        evidence={"world": round(world_land, 4), "earth": LAND_FRACTION,
                  "source": "ETOPO1 (Amante & Eakins 2009)"},
        expectation=Text("Earth: 148.9 of 510.1 million km² is land."),
        units="share of surface", caveat=caveat)
    above = numbers.get("land_above")
    if above:
        parts = Joined((Text("{world} above {height} km (Earth about {earth})", world=_percent(above[int(h)]),
                             height=Figure(h / 1000, ".0f"), earth=_percent(s))
                        for h, s in HYPSOMETRY), "; ")
        report.add(
            "earth.hypsometry", SYSTEM, "info", Text("How high the land stands"),
            Text("Of this world's land: {parts}.", parts=parts),
            evidence={**{f"world_above_{h}_m": round(v, 4) for h, v in above.items()},
                      **{f"earth_above_{int(h)}_m": s for h, s in HYPSOMETRY},
                      "source": "ETOPO1 ice surface; Cogley (1985)"},
            expectation=Text("Earth's land: about 30% above 1 km, 10% above 2 km and "
                             "0.5% above 5 km, nearly all of that in Tibet and the Andes."),
            units="share of land", caveat=caveat)
    zonal = numbers.get("zonal_rain")
    if zonal:
        found = []
        found.append(Text("rain peaks at {latitude}", latitude=_lat(zonal["itcz_lat"])))
        for side in ("north", "south"):
            sub, mid = zonal[f"subtropical_min_{side}_lat"], zonal[f"midlatitude_max_{side}_lat"]
            if side == "north" and mid is not None:
                found.append(Text("northern driest belt at {driest}, storm-track maximum at {wettest}",
                                  driest=_lat(sub), wettest=_lat(mid)))
            elif side == "north":
                found.append(Text("northern driest belt at {driest}, no storm-track maximum", driest=_lat(sub)))
            elif mid is not None:
                found.append(Text("southern driest belt at {driest}, storm-track maximum at {wettest}",
                                  driest=_lat(sub), wettest=_lat(mid)))
            else:
                found.append(Text("southern driest belt at {driest}, no storm-track maximum", driest=_lat(sub)))
        like = (_in_band(zonal["itcz_lat"], ITCZ_BAND)
                and all(_in_band(zonal[f"subtropical_min_{s}_lat"], SUBTROPICAL_BAND)
                        for s in ("north", "south"))
                and all(_in_band(zonal[f"midlatitude_max_{s}_lat"], MIDLATITUDE_BAND)
                        and zonal[f"storm_track_wetter_{s}"] for s in ("north", "south")))
        report.add(
            "earth.zonal_rain", SYSTEM, "info",
            Text("Rain by latitude follows Earth's pattern") if like
            else Text("Rain by latitude differs from Earth's pattern"),
            Text("Averaged round each latitude: {found}.", found=Joined(found, "; ")),
            evidence={key: value for key, value in zonal.items()
                      if not key.startswith("profile_")} | {
                "earth_itcz_band_deg": list(ITCZ_BAND),
                "earth_subtropical_band_deg": list(SUBTROPICAL_BAND),
                "earth_midlatitude_band_deg": list(MIDLATITUDE_BAND),
                "earth_like": like,
                "source": "GPCP v2.3 annual climatology (Adler et al. 2003, 2018)"},
            expectation=Text("Earth: the wettest belt within 10° of the equator, the driest "
                             "near 20–30° in each hemisphere, and a second, wetter belt near "
                             "40–60° under the storm tracks."),
            units="mm/yr", caveat=caveat)
    dry = numbers.get("dry_land_share")
    if dry is not None:
        report.add(
            "earth.dry_land", SYSTEM, "info", Text("Dry land"),
            Text("{share} of this world's land gets under {threshold} mm of rain a year; "
                 "on Earth about {low}–{high} does.", share=f"{dry:.0%}", threshold=Figure(DRY_RAIN_MM, ".0f"),
                 low=f"{DRY_LAND_SHARE[0]:.0%}", high=f"{DRY_LAND_SHARE[1]:.0%}"),
            evidence={"world": round(dry, 4), "earth": list(DRY_LAND_SHARE),
                      "threshold_mm": DRY_RAIN_MM,
                      "source": "Peel, Finlayson & McMahon (2007); GPCP"},
            expectation=Text("Earth: hot and cold deserts, polar deserts included, cover "
                             "about a fifth to three tenths of the land."),
            units="share of land", caveat=caveat)
