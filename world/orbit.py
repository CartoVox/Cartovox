"""Orbital forcing shared by the finished-world and deep-time climate models.

The map generator does not integrate an N-body system.  It does preserve the
parts of an orbit that matter most to a climatology: stellar flux follows the
inverse-square law, eccentricity changes star--planet distance through the
year, obliquity moves the subsolar latitude, and apsidal precession decides
which hemisphere's summer occurs near periapsis.

Deep Time uses deterministic Milankovitch-style quasiperiodic terms.  Their
periods are deliberately expressed in millions of years so geological
snapshots can report the exact state that drove their climate proxy.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Mapping, Optional

import numpy as np


EARTH_RADIUS_KM = 6371.0
EARTH_GRAVITY_MS2 = 9.80665
LUNAR_MASS_EARTH = 0.012300037
SOLAR_MASS_EARTH = 332946.0
AU_KM = 149_597_870.7
# The shipped climate was calibrated at this top-of-atmosphere flux. Keeping a
# named reference lets the user-facing solar_constant control change the heat
# budget instead of accidentally dividing itself back out during calibration.
REFERENCE_SOLAR_CONSTANT_WM2 = 1395.0


#: Where an axial tilt turns the planet over. Past it the pole the author
#: calls north points below the orbital plane (the IAU convention: Uranus is
#: 97.8 degrees, Venus 177.4), so the planet spins against its orbit.
TURNED_OVER_DEG = 90.0


def effective_obliquity(tilt_deg) -> float:
    """The tilt the seasons see: an axial tilt folded into 0..90 degrees.

    Sunlight only knows how far the spin axis leans from the orbit's normal,
    not which end of it the author calls north: a planet tilted 97 degrees
    has the seasons of one tilted 83, and one tilted 180 has none at all.
    What does change past 90 is the spin, which ``config.rotation_sign``
    carries. Every reader that is linear in the tilt (the ITCZ's swing,
    daylight, the noon sun, the midnight-sun circle) takes this; a tilt of
    90 or less is handed back unchanged, the very same number.
    """
    tilt = float(tilt_deg)
    if tilt > TURNED_OVER_DEG:
        return 2.0 * TURNED_OVER_DEG - tilt
    return tilt


def is_turned_over(tilt_deg) -> bool:
    """True for a tilt past 90 degrees: the planet lies turned over."""
    try:
        return float(tilt_deg) > TURNED_OVER_DEG
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class OrbitalState:
    """One fixed orbital configuration used by a climate calculation."""

    age_myr: float
    obliquity_deg: float
    eccentricity: float
    precession_deg: float
    semi_major_axis_au: float
    star_luminosity_solar: float
    star_mass_solar: float
    solar_constant_wm2: float
    milankovitch_enabled: bool = False

    def to_dict(self) -> Dict[str, object]:
        out = asdict(self)
        out["periapsis_distance_au"] = self.semi_major_axis_au * (
            1.0 - self.eccentricity)
        out["apoapsis_distance_au"] = self.semi_major_axis_au * (
            1.0 + self.eccentricity)
        out["annual_mean_stellar_flux_wm2"] = annual_mean_stellar_flux(self)
        out["precession_index"] = float(
            self.eccentricity * np.sin(np.deg2rad(self.precession_deg)))
        return out


def fixed_orbital_state(cfg,
                        override: Optional[Mapping[str, object]] = None
                        ) -> OrbitalState:
    """Resolve a normal world config, optionally using a selected-era state."""
    source = dict(override or {})

    def value(name, fallback):
        item = source.get(name, fallback)
        return fallback if item is None else item

    return OrbitalState(
        age_myr=float(value("age_myr", 0.0)),
        obliquity_deg=float(value(
            "obliquity_deg", getattr(cfg, "axial_tilt_deg", 23.44))),
        eccentricity=float(np.clip(value(
            "eccentricity", getattr(cfg, "orbital_eccentricity", 0.0)),
            0.0, 0.92)),
        precession_deg=float(value(
            "precession_deg", getattr(cfg, "periapsis_phase_deg", 0.0))) % 360.0,
        semi_major_axis_au=max(0.01, float(value(
            "semi_major_axis_au", getattr(cfg, "orbital_distance_au", 1.0)))),
        star_luminosity_solar=max(0.001, float(value(
            "star_luminosity_solar",
            getattr(cfg, "star_luminosity_solar", 1.0)))),
        star_mass_solar=max(0.01, float(value(
            "star_mass_solar", getattr(cfg, "star_mass_solar", 1.0)))),
        solar_constant_wm2=max(1.0, float(value(
            "solar_constant_wm2", getattr(
                cfg, "solar_constant", REFERENCE_SOLAR_CONSTANT_WM2)))),
        milankovitch_enabled=bool(value("milankovitch_enabled", False)),
    )


def _seed_phase(seed: int, salt: int) -> float:
    # Integer mixing avoids Python's salted hash and remains stable everywhere.
    value = (int(seed) * 2654435761 + salt * 2246822519) & 0xFFFFFFFF
    return 2.0 * np.pi * (value / 2**32)


def milankovitch_state(cfg, age_myr: float) -> OrbitalState:
    """Deterministic obliquity, eccentricity, and precession at one era.

    This is a compact quasiperiodic forcing model, not an N-body integration.
    Defaults use the familiar approximately 41 kyr obliquity, 95/405 kyr
    eccentricity, and 23 kyr climatic-precession bands.
    """
    seed = int(getattr(cfg, "seed", 0))
    enabled = bool(getattr(cfg, "milankovitch_enabled", True))
    mean_tilt = float(getattr(cfg, "obliquity_mean_deg", 23.44))
    mean_ecc = float(getattr(cfg, "eccentricity_mean", 0.028))
    if enabled:
        tilt = mean_tilt + float(getattr(
            cfg, "obliquity_amplitude_deg", 2.4)) * np.sin(
                2.0 * np.pi * age_myr / float(getattr(
                    cfg, "obliquity_period_myr", 0.041))
                + _seed_phase(seed, 11))
        eccentricity = (
            mean_ecc
            + float(getattr(cfg, "eccentricity_short_amplitude", 0.018))
            * np.sin(2.0 * np.pi * age_myr / float(getattr(
                cfg, "eccentricity_short_period_myr", 0.095))
                     + _seed_phase(seed, 17))
            + float(getattr(cfg, "eccentricity_long_amplitude", 0.012))
            * np.sin(2.0 * np.pi * age_myr / float(getattr(
                cfg, "eccentricity_long_period_myr", 0.405))
                     + _seed_phase(seed, 23)))
        precession = np.rad2deg(
            2.0 * np.pi * age_myr / float(getattr(
                cfg, "precession_period_myr", 0.023))
            + _seed_phase(seed, 31)) % 360.0
    else:
        tilt = mean_tilt
        eccentricity = mean_ecc
        precession = float(getattr(cfg, "precession_deg", 0.0))

    return OrbitalState(
        age_myr=float(age_myr),
        obliquity_deg=float(np.clip(tilt, 0.0, 90.0)),
        eccentricity=float(np.clip(eccentricity, 0.0, 0.35)),
        precession_deg=float(precession % 360.0),
        semi_major_axis_au=max(0.01, float(getattr(
            cfg, "orbital_distance_au", 1.0))),
        star_luminosity_solar=max(0.001, float(getattr(
            cfg, "star_luminosity_solar", 1.0))),
        star_mass_solar=max(0.01, float(getattr(
            cfg, "star_mass_solar", 1.0))),
        solar_constant_wm2=max(1.0, float(getattr(
            cfg, "solar_constant_wm2", 1395.0))),
        milankovitch_enabled=enabled,
    )


def orbital_distance_au(state: OrbitalState, orbital_phase) -> np.ndarray:
    """Star distance at solar longitude phase (0 = northern midwinter)."""
    phase = np.asarray(orbital_phase, dtype=np.float64)
    true_anomaly = 2.0 * np.pi * phase - np.deg2rad(state.precession_deg)
    e = state.eccentricity
    return state.semi_major_axis_au * (1.0 - e * e) / np.maximum(
        1.0 + e * np.cos(true_anomaly), 1e-9)


def stellar_flux_wm2(state: OrbitalState, orbital_phase) -> np.ndarray:
    """Top-of-atmosphere stellar flux by the inverse-square law."""
    distance = orbital_distance_au(state, orbital_phase)
    return (state.solar_constant_wm2 * state.star_luminosity_solar
            / np.maximum(distance * distance, 1e-12))


def annual_mean_stellar_flux(state: OrbitalState) -> float:
    """Time-mean flux for a Kepler ellipse."""
    return float(
        state.solar_constant_wm2 * state.star_luminosity_solar
        / (state.semi_major_axis_au ** 2
           * np.sqrt(max(1.0 - state.eccentricity ** 2, 1e-9))))


def orbital_time_weights(state: OrbitalState, phases) -> np.ndarray:
    """Residence-time weights for samples equally spaced in solar longitude."""
    distance = orbital_distance_au(state, phases)
    weights = distance * distance  # Kepler's second law: dt/dtheta proportional r^2
    return weights / np.maximum(np.sum(weights), 1e-12)


def saved_illumination(fields) -> Dict[str, object]:
    """The light a saved world was built under, from its saved fields.

    Only a fixed-light build saves the illumination fields, so a world
    without them was built rotating, whatever its settings say now.
    ``fields`` is an open world_data.npz or a mapping of its arrays.
    """
    def scalar(name):
        return float(np.asarray(fields[name]).reshape(-1)[0])
    if ("illumination_fixed" in getattr(fields, "files", fields)
            and bool(np.asarray(fields["illumination_fixed"]).reshape(-1)[0])):
        return {"illumination_mode": "fixed",
                "substellar_lat_deg": scalar("substellar_lat_deg"),
                "substellar_lon_deg": scalar("substellar_lon_deg")}
    return {"illumination_mode": "rotating", "substellar_lat_deg": 0.0,
            "substellar_lon_deg": 0.0}


def fixed_stellar_insolation(lat_rad, lon_rad, substellar_lat_deg,
                             substellar_lon_deg, stellar_flux):
    """Stationary TOA flux in W/m²; projected beam area S max(n·s, 0).

    The illuminated hemisphere integrates to pi R² S, hence global mean S/4.
    This is illumination geometry, not a synchronously rotating circulation model.
    """
    slat, slon = np.deg2rad([substellar_lat_deg, substellar_lon_deg])
    cosine = (np.sin(lat_rad) * np.sin(slat)
              + np.cos(lat_rad) * np.cos(slat) * np.cos(lon_rad - slon))
    return np.asarray(stellar_flux) * np.maximum(cosine, 0.0)


def daily_mean_insolation(lat_rad: np.ndarray, declination_rad: float,
                          stellar_flux: float) -> np.ndarray:
    """Daily-mean top-of-atmosphere insolation, including polar day/night."""
    cos_h = np.clip(
        -np.tan(lat_rad) * np.tan(declination_rad), -1.0, 1.0)
    hour_angle = np.arccos(cos_h)
    q = (stellar_flux / np.pi) * (
        hour_angle * np.sin(lat_rad) * np.sin(declination_rad)
        + np.cos(lat_rad) * np.cos(declination_rad) * np.sin(hour_angle))
    return np.maximum(q, 0.0)


def solar_declination(obliquity_deg: float, orbital_phase):
    """Exact axial-tilt geometry; phase zero is northern midwinter.

    sin(declination) = sin(obliquity) * sin(solar longitude).
    The solar longitude here is 2*pi*phase - pi/2.

    sin(97) is sin(83) in exact arithmetic but not in the last bit of a
    float, so a turned-over tilt is folded first: a 97-degree planet's sun is
    then the very same numbers as an 83-degree one's, all the way down.
    """
    if np.ndim(obliquity_deg) == 0 and is_turned_over(obliquity_deg):
        obliquity_deg = effective_obliquity(obliquity_deg)
    return np.arcsin(np.clip(-np.sin(np.deg2rad(obliquity_deg))
                             * np.cos(2 * np.pi * np.asarray(orbital_phase)), -1, 1))


def annual_insolation_by_latitude(lat_rad: np.ndarray, state: OrbitalState,
                                  samples: int = 48) -> np.ndarray:
    phases = np.linspace(0.0, 1.0, samples, endpoint=False)
    weights = orbital_time_weights(state, phases)
    fields = []
    for phase in phases:
        decl = solar_declination(state.obliquity_deg, phase)
        fields.append(daily_mean_insolation(
            lat_rad, decl, float(stellar_flux_wm2(state, phase))))
    return np.tensordot(weights, np.stack(fields), axes=(0, 0))


def write_orbital_provenance(out_dir: str, climate, tides) -> Dict[str, object]:
    """Record the exact astronomical forcing and the model's honest limits."""
    from .manifest import atomic_write_json

    seasonal_samples = {}
    for name, season in getattr(climate, "seasons", {}).items():
        seasonal_samples[name] = {
            "declination_deg": float(season["declination_deg"]),
            "orbital_distance_au": float(season["orbital_distance_au"]),
            "stellar_flux_wm2": float(season["stellar_flux_wm2"]),
        }

    data = {
        "schema_version": 1,
        "illumination": {
            "mode": climate.cfg.illumination_mode,
            "substellar_lat_deg": climate.cfg.substellar_lat_deg,
            "substellar_lon_deg": climate.cfg.substellar_lon_deg,
            "model": "stationary projected-beam forcing with approximate climate response" if climate.cfg.illumination_mode == "fixed" else "rotating daily-mean forcing",
            "synchronous_rotation_gcm": False,
        },
        "orbital_state": dict(climate.orbital_state),
        "seasonal_samples": seasonal_samples,
        "climate_response": {
            "radiative_temperature_offset_c": float(
                climate.radiative_temperature_offset_c),
            "surface_pressure_bar": float(climate.cfg.surface_pressure_bar),
            "pressure_temperature_offset_c": float(
                climate.pressure_temperature_offset_c),
            "greenhouse_temperature_offset_c": float(
                climate.greenhouse_temperature_offset_c),
            "ocean_salinity_ppt": float(climate.cfg.ocean_salinity_ppt),
            "target_ice_fraction": (
                None if climate.cfg.target_ice_fraction < 0
                else float(climate.cfg.target_ice_fraction)),
            "ice_target_temperature_offset_c": float(
                climate.ice_target_temperature_offset_c),
            "realized_ice_fraction": float(climate.realized_ice_fraction),
        },
        "tides": dict(tides.stats),
        "model_scope": {
            "stellar_flux_uses_inverse_square_law": True,
            "eccentric_orbit_uses_kepler_residence_time": True,
            "deep_time_cycles_are_quasiperiodic_forcing": True,
            "n_body_orbital_integration": False,
            "tides_are_hourly_hydrodynamics": False,
            "notes": [
                "Milankovitch-style cycles alter forcing but do not integrate planetary perturbations.",
                "Tidal range combines equilibrium forcing with shelf and coastal-shape amplification.",
                "Tidal output is climatological and must not be read as a tide table.",
                "Atmospheric pressure and greenhouse warming use explicit compact response parameters, not radiative transfer.",
                "When an ice target is set, the reported global temperature offset is tuned to that target; ice is otherwise emergent.",
            ],
        },
    }
    from .exomoon import describe as describe_exomoon
    exomoon = describe_exomoon(climate.cfg)
    if exomoon is not None:
        # A moon of a giant: every host term, and the ones that are still
        # approximations said so (world/exomoon.py).
        data["exomoon"] = exomoon
        data["illumination"]["model"] = (
            "rotating daily-mean forcing on a host-locked moon: synodic day, "
            "near-side eclipses and host light")
        data["model_scope"]["host_locked_moon_is_approximation"] = True
        data["model_scope"]["notes"].extend(exomoon["approximations"])
    atomic_write_json(f"{out_dir}/orbital_forcing.json", data)
    return {
        "manifest": "orbital_forcing.json",
        "illumination": data["illumination"],
        "obliquity_deg": data["orbital_state"]["obliquity_deg"],
        "eccentricity": data["orbital_state"]["eccentricity"],
        "annual_mean_stellar_flux_wm2": data["orbital_state"][
            "annual_mean_stellar_flux_wm2"],
        "median_coastal_tidal_range_m": data["tides"][
            "median_coastal_range_m"],
    }
