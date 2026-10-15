"""Astronomical inputs for ground readings from the saved climate snapshot.

The archive stores orbital geometry and time-mean stellar flux. Together they
recover the phase-dependent flux without guessing the original star luminosity.
Older archives can use their forcing report, then normalized planet settings.
"""
from dataclasses import dataclass

import numpy as np

from .orbit import OrbitalState, fixed_orbital_state, orbital_distance_au, stellar_flux_wm2, solar_declination

GROUND_READING_VERSION = 3
GROUND_STATUS_NOTES = {
    'fixed_illumination': 'Daily midday/pre-dawn ground estimates are unavailable under permanent illumination; the daily-cycle solver does not model this scenario.',
    'available': 'Ground temperature estimate available.',
    'water_surface': 'The dry-ground temperature model does not apply to water.',
    'shaded_or_wet': 'The temperature model applies to open, dry ground; this surface is outside its scope.',
    'missing_climate': 'Ground temperature is unavailable because saved seasonal air temperatures are missing.',
    'missing_biome': 'Ground temperature is unavailable because the saved surface classification is missing.',
    'invalid_inputs': 'Ground temperature is unavailable because its saved inputs are invalid.',
    'nonconverged': 'Ground temperature is unavailable because the daily heat cycle did not settle within the solver limit.',
}


def ground_status(reason):
    """One availability vocabulary for derived readings and recorded plans."""
    return {'status': ('available' if reason == 'available' else
                       'not_applicable' if reason in ('water_surface', 'shaded_or_wet') else
                       'unavailable'), 'reason': reason, 'note': GROUND_STATUS_NOTES[reason]}


def normalise_ground_status(value):
    """Retain a known recorded reason; never invent one for a legacy plan."""
    if (isinstance(value, dict) and isinstance(value.get('reason'), str)
            and value['reason'] in GROUND_STATUS_NOTES):
        result = ground_status(value['reason'])
        if value.get('status') == result['status']:
            return result
    return None


GEOMETRY = {
    'orbital_obliquity_deg': 'obliquity_deg',
    'orbital_eccentricity': 'eccentricity',
    'orbital_precession_deg': 'precession_deg',
    'orbital_distance_au': 'semi_major_axis_au',
}


def _scalar(fields, name):
    value = np.asarray(fields[name])
    if value.size != 1 or value.dtype.kind not in 'iuf' or not np.isfinite(value).all():
        raise ValueError(f'Invalid saved ground forcing: {name}')
    return float(value.reshape(-1)[0])


@dataclass(frozen=True)
class GroundForcing:
    orbit: OrbitalState
    annual_flux_wm2: float | None
    sources: tuple
    surface_pressure_bar: float = 1.0
    gravity_ms2: float = 9.80665

    def flux(self, phase):
        if self.annual_flux_wm2 is None:
            return stellar_flux_wm2(self.orbit, phase)
        distance = orbital_distance_au(self.orbit, phase)
        return (self.annual_flux_wm2 * self.orbit.semi_major_axis_au**2
                * np.sqrt(1 - self.orbit.eccentricity**2) / distance**2)

    def declination_deg(self, phase):
        return np.rad2deg(solar_declination(self.orbit.obliquity_deg, phase))

    def evidence(self):
        return {'reading_version': GROUND_READING_VERSION, 'sources': dict(self.sources),
                'obliquity_deg': self.orbit.obliquity_deg,
                'eccentricity': self.orbit.eccentricity,
                'precession_deg': self.orbit.precession_deg,
                'semi_major_axis_au': self.orbit.semi_major_axis_au,
                'annual_flux_wm2': self.annual_flux_wm2,
                'flux_unit': 'W/m2', 'declination_unit': 'degrees',
                'atmosphere': {'model': 'dry-air grey column',
                    'source': 'normalized planet config',
                    'surface_pressure_bar': self.surface_pressure_bar,
                    'gravity_ms2': self.gravity_ms2,
                    'pressure_unit': 'bar', 'gravity_unit': 'm/s2',
                    'gas_constant_j_kg_k': 287.0}}


def saved_ground_forcing(cfg, fields, legacy=None):
    available = set(fields.files if hasattr(fields, 'files') else fields)
    legacy = legacy if isinstance(legacy, dict) else {}
    overrides = {key: legacy[key] for key in GEOMETRY.values() if key in legacy}
    if 'annual_mean_stellar_flux_wm2' not in available:
        overrides.update({key: legacy[key] for key in ('solar_constant_wm2', 'star_luminosity_solar')
                          if key in legacy})
    sources = {}
    for field, key in GEOMETRY.items():
        sources[key] = 'legacy forcing report' if key in legacy else 'normalized planet config'
        if field in available:
            overrides[key] = _scalar(fields, field)
            sources[key] = 'saved climate archive'
    orbit = fixed_orbital_state(cfg, overrides)
    # Present archive values must be usable, rather than silently falling back
    # or being clipped by fixed_orbital_state's config normalization.
    for field, key in GEOMETRY.items():
        if field in available:
            value = overrides[key]
            valid = (0 <= value <= 180 if key == 'obliquity_deg' else
                     0 <= value <= .92 if key == 'eccentricity' else
                     value >= .01 if key == 'semi_major_axis_au' else True)
            if not valid:
                raise ValueError(f'Invalid saved ground forcing: {field}')
    annual = None
    if 'annual_mean_stellar_flux_wm2' in available:
        annual = _scalar(fields, 'annual_mean_stellar_flux_wm2')
        if annual <= 0:
            raise ValueError('Invalid saved ground forcing: annual_mean_stellar_flux_wm2')
        sources['stellar_flux'] = 'saved climate annual mean, reconstructed by orbital phase'
    else:
        sources['stellar_flux'] = ('legacy forcing report and normalized planet config'
                                   if legacy else 'normalized planet config')
    if not all(np.isfinite(value) for value in (orbit.obliquity_deg, orbit.eccentricity,
            orbit.precession_deg, orbit.semi_major_axis_au, orbit.star_luminosity_solar,
            orbit.solar_constant_wm2)):
        raise ValueError('Invalid saved ground forcing report')
    return GroundForcing(orbit, annual, tuple(sources.items()),
                         float(cfg.surface_pressure_bar), float(cfg.gravity))
