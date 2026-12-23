"""Read-only spherical sky geometry and explicitly authored sky scenarios.

Circular test-body orbits, geometric eclipses and an isotropic fictional star
catalogue. No N-body integration, atmospheric refraction or physics feedback.
"""
from __future__ import annotations

import base64
import functools
import io
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np

from .config import load_saved_config, rotation_sign
from .manifest import atomic_write_json
from .orbit import AU_KM, EARTH_RADIUS_KM, EARTH_GRAVITY_MS2, LUNAR_MASS_EARTH, SOLAR_MASS_EARTH

FILE = 'sky_scenario.json'
VERSION = 1
MOON_FIELDS = {'mass_lunar': (1e-8, 1000., .1), 'radius_km': (1., 100000., 800.),
               'distance_km': (100., 1e8, 200000.), 'inclination_deg': (0., 180., 5.),
               'node_deg': (0., 360., 0.), 'phase_deg': (0., 360., 0.), 'albedo': (.001, 1., .12)}
PLANET_FIELDS = {'radius_earth': (.01, 100., 1.), 'distance_au': (.01, 1000., 1.7),
                 'phase_deg': (0., 360., 90.), 'albedo': (.001, 1., .3)}
IMPACT_FIELDS = {'lat': (-90, 90, 0), 'lon': (-180, 180, 0), 'radius_km': (1, 3000, 25)}
DEFAULT = {'schema_version': VERSION, 'star_radius_solar': 1., 'primary_radius_km': 1737.4,
           'primary_node_deg': 0., 'primary_phase_deg': 0., 'magnetic_lat': 80.,
           'magnetic_lon': -72., 'activity': 2., 'star_seed': 0,
           'moons': [], 'host_moons': [], 'planets': [], 'impacts': [], 'constellation_names': [],
           # An asteroid belt between these orbits, AU from the star; 0 is none
           # (world/planetary_system.py orrery).
           'belt_inner_au': 0., 'belt_outer_au': 0., 'solstice_eclipse': 'none'}
SOLSTICE_LONGITUDES = {'north': 90., 'south': 270.}
LAYERS = ('daylight', 'polar', 'aurora', 'eclipse', 'impacts', 'craters', 'stars')
SUN_RADIUS_KM = 695700
#: The impact history's crater states and their colours on the overview.
CRATER_COLOURS = {'fresh': '#ffb35c', 'worn': '#d9c08a', 'eroded': '#8f9aa6'}
#: The overview raster: one-degree cells, whatever the saved grid.
OVERVIEW_SHAPE = (180, 360)
#: A disc world's overview: the disc itself, this many pixels across, its
#: frame reaching a little past the rim (world/disc_worlds.py).
DISC_PIXELS = 360
STAR_COUNT = 480
LIMITS = ('Geometric test-body sky; circular moon/companion orbits, no refraction or atmospheric '
          'extinction; moons\' nodes turn at a first-order rate scaled to the Moon\'s 18.6 years. '
          'Moon stability is a short N-body run, and extra moons '
          'change the tides of the next full build but not the climate. Aurora and '
          'impact zones are authored scenarios, not forecasts. The impact history is drawn from a '
          'size-frequency law and the world\'s air and erosion, not a record of this world\'s past.')


def number(value, low, high, name):
    if isinstance(value, bool):
        raise ValueError(name + ' must be a number')
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(name + ' must be a number') from exc
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError(f'{name} must be between {low:g} and {high:g}')
    return result


def _clean_name(name):
    if (not isinstance(name, str) or not name.strip() or len(name) > 80
            or any(ord(c) < 32 for c in name)):
        raise ValueError('Use a name of 1–80 characters')
    return name.strip()


def clean(value):
    if not isinstance(value, dict):
        raise ValueError('Sky setup must be an object')
    from .orrery_editor import PLANET_KEYS, clean_system, planet_details
    if set(value) - set(DEFAULT) - {"system"}:
        raise ValueError('Unknown sky setup field')
    if value.get('schema_version', VERSION) != VERSION:
        raise ValueError('Unsupported sky setup version')
    out = dict(DEFAULT)
    if "system" in value:
        out["system"] = clean_system(value["system"])
    solstice = value.get('solstice_eclipse', 'none')
    if solstice not in ('none', *SOLSTICE_LONGITUDES):
        raise ValueError('Choose a summer solstice for the authored eclipse.')
    out['solstice_eclipse'] = solstice
    for key, low, high in [('star_radius_solar', .01, 1000), ('primary_radius_km', 1, 100000),
                           ('primary_node_deg', 0, 360), ('primary_phase_deg', 0, 360),
                           ('magnetic_lat', -90, 90), ('magnetic_lon', -180, 180),
                           ('activity', 0, 9), ('star_seed', 0, 2147483647),
                           ('belt_inner_au', 0, 1000), ('belt_outer_au', 0, 1000)]:
        out[key] = number(value.get(key, DEFAULT[key]), low, high, key)
    if out['belt_inner_au'] > 0 and out['belt_outer_au'] <= out['belt_inner_au']:
        raise ValueError('The belt must end farther out than it begins')
    if out['star_seed'] != int(out['star_seed']):
        raise ValueError('Sky seed must be an integer')
    out['star_seed'] = int(out['star_seed'])
    for kind, specs, limit in [('moons', MOON_FIELDS, 8), ('host_moons', MOON_FIELDS, 8), ('planets', PLANET_FIELDS, 16),
                               ('impacts', IMPACT_FIELDS, 64)]:
        rows = value.get(kind, [])
        if not isinstance(rows, list) or len(rows) > limit:
            raise ValueError(f'At most {limit} {kind} are supported')
        out[kind] = []
        for i, row in enumerate(rows):
            # A sibling planet may carry its colour on the orrery and the sky chart.
            extra = {'colour', *PLANET_KEYS} if kind == 'planets' else set()
            if not isinstance(row, dict) or set(row) - {'name', *specs, *extra}:
                raise ValueError('Unknown ' + kind + ' field')
            name = _clean_name(row.get('name', f'{kind.title()} {i + 1}'))
            cleaned = dict(name=name, **{
                key: number(row.get(key, default), low, high, key)
                for key, (low, high, default) in specs.items()})
            if extra and row.get('colour'):
                from .planetary_system import colour
                given = colour(row['colour'], '')
                if not given:
                    raise ValueError('A planet colour is written #rrggbb')
                cleaned['colour'] = given
            if extra and PLANET_KEYS.intersection(row):
                cleaned.update(planet_details({**row, **cleaned}))
            out[kind].append(cleaned)
    names = value.get('constellation_names', [])
    if (not isinstance(names, list) or len(names) > 12
            or any(not isinstance(n, str) or len(n) > 80 or any(ord(c) < 32 for c in n)
                   for n in names)):
        raise ValueError('Use at most twelve constellation names, up to 80 characters each')
    out['constellation_names'] = names
    return out


def load(world_dir):
    path = Path(world_dir) / FILE
    # A corrupt authored setup is surfaced, never silently replaced by defaults.
    return clean(json.loads(path.read_text(encoding='utf-8'))) if path.exists() else clean({})


def authored_moon_count(world_dir):
    """An optional map fact. The sky editor itself reports unreadable setups."""
    try:
        return len(load(world_dir)["moons"])
    except (OSError, ValueError, TypeError):
        return 0


def aurora_oval_of(setup):
    """The auroral oval of a sky setup: rings at one magnetic latitude round
    each magnetic pole, nearer the equator in a more active scenario, and
    its half width (where the glow falls to 1/e)."""
    activity = float(setup['activity'])
    return {'magnetic_lat': float(setup['magnetic_lat']), 'magnetic_lon': float(setup['magnetic_lon']),
            'activity': activity, 'magnetic_latitude_deg': 68 - 1.6 * activity,
            'half_width_deg': 3 + .3 * activity}


def aurora_oval(world_dir):
    """The saved scenario's auroral oval, for the World map's weather (the
    Sky window paints the same ring on its aurora layer). Reads only the
    sky setup."""
    return aurora_oval_of(load(world_dir))


def revision(world_dir):
    from .calendar import ORBITAL_FORCING_FILE
    from .freshness import input_stamp, digest
    from .sky_constellations import FILE as EDITS
    return digest({'reading': VERSION, 'inputs': input_stamp(
        world_dir, ('world_config.json', 'world_data.npz', ORBITAL_FORCING_FILE, FILE, EDITS))})


class StaleSky(ValueError):
    """The saved inputs changed after the explorer read them."""


def save(world_dir, body):
    if body.get('revision') != revision(world_dir):
        raise StaleSky('Sky inputs changed; reopen the explorer before saving')
    setup = clean(body.get('setup'))
    atomic_write_json(str(Path(world_dir) / FILE), setup)
    return {'setup': setup, 'revision': revision(world_dir)}


def unit(lat, lon):
    lat, lon = np.deg2rad(lat), np.deg2rad(lon)
    return np.stack(np.broadcast_arrays(np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                                        np.sin(lat)), axis=-1)


def rz(vec, angle):
    x, y, z = np.moveaxis(np.asarray(vec), -1, 0)
    c, s = np.cos(angle), np.sin(angle)
    return np.stack((c * x - s * y, s * x + c * y, z), axis=-1)


def equatorial(vec, tilt):
    x, y, z = np.moveaxis(np.asarray(vec), -1, 0)
    c, s = np.cos(tilt), np.sin(tilt)
    return np.stack((x, c * y - s * z, s * y + c * z), axis=-1)


def bodies(cfg, setup, day):
    from .orbit import (effective_obliquity, periapsis_solar_longitude_deg,
                        precessed_periapsis_phase_deg)
    phase = precessed_periapsis_phase_deg(cfg)
    lon = solar_longitude(day, cfg.year_length_days, cfg.orbital_eccentricity,
                          phase)
    tilt = math.radians(effective_obliquity(cfg.axial_tilt_deg))
    # The climate's phase, measured from northern midwinter, turned into the
    # solar longitude of the closest approach for both elapsed time and
    # radius, so the sky's near point is the climate's and the calendar's.
    true_anomaly = lon - math.radians(periapsis_solar_longitude_deg(phase))
    star_distance = (cfg.orbital_distance_au * AU_KM * (1 - cfg.orbital_eccentricity ** 2)
                     / (1 + cfg.orbital_eccentricity * math.cos(true_anomaly)))
    sun = equatorial(np.array([math.cos(lon), math.sin(lon), 0.]), tilt)
    planet_mass = cfg.gravity / EARTH_GRAVITY_MS2 * (cfg.radius_km / EARTH_RADIUS_KM) ** 2
    moons = []
    if cfg.moon_mass_lunar > 0:
        moons.append(dict(name='Dominant moon', mass_lunar=cfg.moon_mass_lunar,
                          radius_km=setup['primary_radius_km'], distance_km=cfg.moon_distance_km,
                          inclination_deg=cfg.moon_inclination_deg,
                          node_deg=setup['primary_node_deg'], phase_deg=setup['primary_phase_deg'],
                          albedo=.12, period=cfg.moon_orbital_period_days))
    for row in setup['moons']:
        row = dict(row)
        # Earth-Moon calibrated Kepler period, converted from 24h to local days.
        row['period'] = (27.3217 * (row['distance_km'] / 384400.) ** 1.5
                         * math.sqrt((1 + LUNAR_MASS_EARTH)
                                     / (planet_mass + row['mass_lunar'] * LUNAR_MASS_EARTH))
                         * 24 / cfg.day_length_hours)
        moons.append(row)
    # The star's pull turns each moon's orbit backwards round the planet's
    # (world/orbit.py moon_node_period_years): the node set is the one on the
    # first day of the year built, and the eclipse seasons come a little
    # earlier through the year, as Earth's do by some 19 days.
    from .orbit import EARTH_YEAR_DAYS, moon_node_period_years
    earth_day = cfg.day_length_hours / 24.
    for row in moons:
        node = row['node_deg']
        turn = moon_node_period_years(cfg.year_length_days * earth_day, row['period'] * earth_day,
                                      row['inclination_deg'])
        if turn:
            node -= 360. * day * earth_day / (turn * EARTH_YEAR_DAYS)
        # The moon keeps its pace along its orbit; only the plane turns, so
        # its angle from the node grows by what the node gave back.
        angle = (2 * np.pi * day / row['period'] + math.radians(row['phase_deg'])
                 + math.radians(row['node_deg'] - node))
        orbit = equatorial(np.array([math.cos(angle), math.sin(angle), 0.]),
                           math.radians(row['inclination_deg']))
        row['position'] = equatorial(rz(orbit, math.radians(node)),
                                     tilt) * row['distance_km']
    return sun, star_distance, moons, planet_mass, lon, tilt


def screen(cfg, moons, mass, *, extended=False):
    from .ui_text import Text
    hill = (cfg.orbital_distance_au * AU_KM * (1 - cfg.orbital_eccentricity)
            * (mass / (3 * cfg.star_mass_solar * SOLAR_MASS_EARTH)) ** (1 / 3))
    warnings = []
    if sum(m['mass_lunar'] for m in moons) * LUNAR_MASS_EARTH > .05 * mass:
        warnings.append(Text('Combined satellite mass challenges the test-body approximation.'))
    ordered = sorted(moons, key=lambda m: m['distance_km'])
    for m in ordered:
        # Fluid Roche limit rewritten using mass and radius ratios.
        roche = 2.44 * m['radius_km'] * (mass / (m['mass_lunar'] * LUNAR_MASS_EARTH)) ** (1 / 3)
        if m['distance_km'] * (1 - m.get('eccentricity', 0)) <= max(roche, cfg.radius_km + m['radius_km']):
            warnings.append(Text('{name} intersects the planet or fluid Roche limit.', name=m['name']))
        if m['distance_km'] * (1 + m.get('eccentricity', 0)) >= .3 * hill:
            warnings.append(Text('{name} exceeds the conservative Hill-radius screen.', name=m['name']))
        if m['mass_lunar'] * LUNAR_MASS_EARTH > .05 * mass:
            warnings.append(Text('{name} has enough mass to challenge the test-body approximation.', name=m['name']))
    for a, b in zip(ordered, ordered[1:]):
        mutual = ((a['distance_km'] + b['distance_km']) / 2
                  * ((a['mass_lunar'] + b['mass_lunar']) * LUNAR_MASS_EARTH / (3 * mass)) ** (1 / 3))
        if (b['distance_km'] * (1 - b.get('eccentricity', 0))
                - a['distance_km'] * (1 + a.get('eccentricity', 0)) < 4 * mutual):
            warnings.append(Text('{name} and {other} are closely spaced by the mutual Hill screen.',
                                 name=a['name'], other=b['name']))
    # The moons run together, pulling on one another, with the star's tide
    # (world/moon_stability.py): what the screens cannot see one moon at a time.
    from .moon_stability import run
    nbody = run(moons, planet_mass_earth=mass, planet_radius_km=float(cfg.radius_km),
                star_mass_solar=float(cfg.star_mass_solar), orbit_au=float(cfg.orbital_distance_au),
                year_days=float(cfg.year_length_days) * float(cfg.day_length_hours) / 24.0,
                tilt_deg=float(cfg.axial_tilt_deg), hill_km=hill, extended=extended)
    screening_warnings = warnings.copy()
    for event in nbody['events']:
        warnings.append(f"Unstable set of moons: {event} within "
                        f"{max(nbody['simulated_days'], 0.1):g} days in an N-body run")
    return dict(hill_radius_km=round(hill), warnings=warnings, screening_warnings=screening_warnings,
                screening_messages=[warning.message() for warning in screening_warnings],
                stability_verified=bool(moons) and nbody['stable'] and nbody['complete'],
                n_body=nbody,
                basis=f"Roche/Hill/mutual-spacing screens and an N-body run over "
                      f"{nbody['outer_orbits']:g} orbits of the outermost moon "
                      f"({nbody['simulated_days']:g} Earth days); not a proof of stability over "
                      f"the system's age.")


def moon_set(cfg, setup):
    """What the planet's moons do together, for the Sky setup's moons: the
    equilibrium tide they raise between them (each moon's range, added, as
    the build's tides add them: world/tides.py) beside the dominant moon's
    alone, and whether together they steady the tilt (world/orbit.py
    ``moons_steady_tilt``). A host-locked moon's axis is its host's, so it
    has no tilt reading."""
    from .exomoon import enabled as is_exomoon
    from .orbit import moons_steady_tilt
    from .tides import moon_equilibrium_range_m, planet_mass_earth
    radius_km = float(cfg.radius_km)
    planet = planet_mass_earth(cfg)
    main = (moon_equilibrium_range_m(radius_km, planet, dict(
        mass_lunar=cfg.moon_mass_lunar, distance_km=cfg.moon_distance_km,
        inclination_deg=cfg.moon_inclination_deg)) if cfg.moon_mass_lunar > 0 else 0.0)
    added = [moon_equilibrium_range_m(radius_km, planet, moon) for moon in setup['moons']]
    tides = bool(getattr(cfg, 'tides_enabled', True))
    tilt = None if is_exomoon(cfg) else moons_steady_tilt(cfg, setup['moons'])
    return dict(added=len(setup['moons']),
                main_range_m=round(main, 4) if tides else 0.0,
                added_range_m=round(sum(added), 4) if tides else 0.0,
                total_range_m=round(main + sum(added), 4) if tides else 0.0,
                tides_enabled=tides,
                tilt=None if tilt is None else dict(
                    moons_share=round(tilt['moons_share'], 4),
                    earth_moon_share=round(tilt['earth_moon_share'], 4),
                    steadied=tilt['steadied']))


def local_angles(position, observer):
    delta = position - observer
    length = np.linalg.norm(delta, axis=-1)
    return delta / np.maximum(length[..., None], 1e-12), length


def solar_longitude(day, year, eccentricity=0., periapsis=0.):
    """Solar longitude on a calendar day; ``periapsis`` is the closest
    approach's phase after northern midwinter, as the climate measures it."""
    from .calendar import _true_anomaly_to_mean
    from .orbit import periapsis_solar_longitude_deg
    e = float(eccentricity)
    p = math.radians(periapsis_solar_longitude_deg(periapsis))
    mean = _true_anomaly_to_mean(-p, e) + 2 * math.pi * (day % year) / year
    anomaly = mean
    for _ in range(20):
        anomaly -= (anomaly - e * math.sin(anomaly) - mean) / (1 - e * math.cos(anomaly))
    return (2 * math.atan2(math.sqrt(1 + e) * math.sin(anomaly / 2),
                           math.sqrt(1 - e) * math.cos(anomaly / 2)) + p) % (2 * math.pi)


def meteor_streams(cfg, solar_lon, tilt, theta, zenith):
    """Three seed-derived stream encounters, in the same sky frame as the stars.

    Each hypothetical parent crosses at its perihelion, at the planet's
    orbital radius there. Speeds are relative to the local circular speed.
    No observed parent or meteor flux is available for a generated world.
    """
    if cfg.surface_pressure_bar <= 0:
        return []
    from .orbit import periapsis_solar_longitude_deg, precessed_periapsis_phase_deg
    from .calendar import day_for_solar_longitude
    phase_deg = precessed_periapsis_phase_deg(cfg)
    peri = math.radians(periapsis_solar_longitude_deg(phase_deg))
    rng = np.random.default_rng((int(cfg.seed) ^ 0x5A71C) % (2 ** 64))
    phase = rng.uniform(0., 2 * math.pi)
    result = []
    for index in range(3):
        peak = (phase + (index + rng.uniform(-.15, .15)) * 2 * math.pi / 3) % (2 * math.pi)
        width = math.radians(rng.uniform(2., 8.))
        inclination = rng.uniform(-math.pi, math.pi)
        parent_speed = math.sqrt(1 + rng.uniform(.12, .95))
        # Solar longitude points towards the star. The planet's radius
        # vector points the other way, and its forward tangent is 90° ahead.
        radial = np.array([-math.cos(peak), -math.sin(peak), 0.])
        tangent = np.array([-radial[1], radial[0], 0.])
        eccentricity = cfg.orbital_eccentricity
        anomaly = peak - peri
        tangential_speed = math.sqrt(1 + eccentricity * math.cos(anomaly))
        velocity = (tangent * tangential_speed
                    + radial * eccentricity * math.sin(anomaly) / tangential_speed)
        parent = parent_speed * (tangent * math.cos(inclination)
                                 + np.array([0., 0., math.sin(inclination)]))
        radiant = velocity - parent
        radiant = equatorial(radiant / np.linalg.norm(radiant), tilt)
        separation = math.remainder(solar_lon - peak, 2 * math.pi)
        result.append({
            'id': index + 1, 'peak_solar_longitude_deg': round(math.degrees(peak), 2),
            'width_deg': round(math.degrees(width), 2),
            'peak_day': round(day_for_solar_longitude(math.degrees(peak), cfg.year_length_days,
                                                       eccentricity, phase_deg), 2),
            'relative_activity': round(math.exp(-.5 * (separation / width) ** 2), 4),
            'radiant_altitude_deg': round(math.degrees(math.asin(float(np.clip(
                np.dot(rz(radiant, -theta), zenith), -1, 1)))), 2),
        })
    return sorted(result, key=lambda row: row['peak_solar_longitude_deg'])


def daylight_hours(latitude_rad, declination_rad, day_hours):
    cosine = -np.tan(latitude_rad) * np.tan(declination_rad)
    return day_hours * np.arccos(np.clip(cosine, -1, 1)) / np.pi


def eclipse_class(observer, sun_position, star_radius, moon_position, moon_radius):
    sun, sun_distance = local_angles(sun_position, observer)
    moon, moon_distance = local_angles(moon_position, observer)
    sun_radius = np.arcsin(np.clip(star_radius / sun_distance, 0, 1))
    moon_radius = np.arcsin(np.clip(moon_radius / moon_distance, 0, 1))
    separation = np.arccos(np.clip(np.sum(sun * moon, axis=-1), -1, 1))
    lit = np.sum(sun * observer, axis=-1) > 0
    return np.where(lit & (moon_distance < sun_distance) & (separation < sun_radius + moon_radius),
                    np.where(separation + sun_radius <= moon_radius, 3,
                             np.where(separation + moon_radius <= sun_radius, 2, 1)), 0)


def _saved_sky(world_dir):
    """The saved world's config with its recorded orbit and light, and its setup."""
    from .calendar import saved_climate_orbit
    from .environment_maps import saved_orbit
    from .orbit import fixed_orbital_state, periapsis_longitude_from_phase, saved_illumination
    saved = json.loads((Path(world_dir) / 'world_config.json').read_text(encoding='utf-8'))
    cfg, _ = load_saved_config(saved)
    if cfg.world_shape == "flat":
        return cfg, load(world_dir)
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as archive:
        orbit = saved_orbit(archive)
        illumination = saved_illumination(archive)
    state = fixed_orbital_state(cfg, saved_climate_orbit(world_dir, archive_orbit=orbit))
    # The saved phase already includes precession. Keep the recorded position
    # while the axial-wobble view reads the authored epoch separately.
    cfg = replace(cfg, axial_tilt_deg=state.obliquity_deg,
                  orbital_eccentricity=state.eccentricity, orbital_distance_au=state.semi_major_axis_au,
                  longitude_of_periapsis_deg=periapsis_longitude_from_phase(state.precession_deg),
                  precession_year=0.0, **illumination)
    return cfg, load(world_dir)


#: A bright star this close to a celestial pole is that pole's star
#: (world/star_chart.py draws it by the same rule).
POLE_STAR_DEG = 4.0
POLE_STAR_MAGNITUDE = 3.5
#: Steps round the cone the next pole star is looked for in.
POLE_SEARCH_STEPS = 720


def axis_of(world_dir, cfg):
    """Where the spin axis stands on its cone in the simulated year.

    The catalogue's stars are fixed in the sky of year 0 of the wobble,
    with the tilt the author set. As the axis goes round the orbit's normal
    (world/orbit.py ``axial_precession_deg``) the celestial pole walks
    through those stars on a circle as wide as the tilt, so the pole star
    changes. ``cfg`` is ``_saved_sky``'s, whose tilt is the one the climate
    simulated; the wobble is read from the saved settings.
    """
    if getattr(cfg, "world_shape", None) == "flat":
        return None
    from .orbit import axial_precession_deg, effective_obliquity, wobble_sense
    try:
        saved = json.loads((Path(world_dir) / 'world_config.json').read_text(encoding='utf-8'))
        authored, _ = load_saved_config(saved)
    except (OSError, ValueError):
        authored = cfg
    from .exomoon import enabled as is_exomoon
    # A moon's host sets its tilt, so its sky's year 0 is the tilt simulated.
    mean = cfg.axial_tilt_deg if is_exomoon(authored) else authored.axial_tilt_deg
    return dict(precession_deg=axial_precession_deg(authored),
                period_years=float(authored.precession_period_years or 0.0),
                # A planet turned over wobbles the other way round its cone.
                sense=wobble_sense(authored),
                epoch_tilt_deg=effective_obliquity(mean),
                tilt_deg=effective_obliquity(cfg.axial_tilt_deg))


def _ecliptic_stars(stars, axis):
    """The catalogue's stars, fixed against the orbit rather than the axis."""
    return equatorial_inverse(stars, math.radians(axis['epoch_tilt_deg']))


def equatorial_inverse(vec, tilt):
    x, y, z = np.moveaxis(np.asarray(vec), -1, 0)
    c, s = np.cos(tilt), np.sin(tilt)
    return np.stack((x, c * y + s * z, -s * y + c * z), axis=-1)


def precessed_stars(stars, axis):
    """The catalogue's stars in the sky of the simulated year.

    The equinox has slipped back ``precession_deg`` along the orbit, so every
    star's longitude along the orbit has grown by it, and the equator is
    tilted by this year's tilt. Year 0 at the set tilt is the catalogue as
    it was drawn, exactly.
    """
    if not axis or (axis['precession_deg'] == 0.0
                    and axis['tilt_deg'] == axis['epoch_tilt_deg']):
        return stars
    turned = rz(_ecliptic_stars(stars, axis), math.radians(axis['precession_deg']))
    return equatorial(turned, math.radians(axis['tilt_deg']))


def _pole_at(precession_deg, tilt_deg, north=True):
    """The celestial pole, in the frame fixed against the orbit."""
    tilt = math.radians(tilt_deg)
    pole = np.array([0.0, math.sin(tilt), math.cos(tilt)])
    return rz(pole if north else -pole, -math.radians(precession_deg))


def celestial_pole(stars, magnitudes, axis, named, ids=None):
    """The pole stars now and the next bright star the north pole reaches.

    ``stars`` are the year-0 catalogue's unit vectors; ``named`` maps a star
    to its name, where it has one. ``ids`` are the stars' ids row for row
    (the author's sky, world/sky_constellations.py), else their rows.
    """
    limit = math.cos(math.radians(POLE_STAR_DEG))
    bright = np.flatnonzero(np.asarray(magnitudes) <= POLE_STAR_MAGNITUDE)
    fixed = _ecliptic_stars(stars, axis)[bright]

    def star(index, pole):
        away = math.degrees(math.acos(float(np.clip(fixed[index] @ pole, -1, 1))))
        row = int(bright[index])
        found = row if ids is None else ids[row]
        return dict(id=found, pole_distance_deg=round(away, 2),
                    magnitude=round(float(magnitudes[row]), 2), **named(found))

    def nearest(pole):
        closeness = fixed @ pole
        index = int(np.argmax(closeness)) if closeness.size else -1
        return star(index, pole) if index >= 0 and closeness[index] >= limit else None

    psi, tilt = axis['precession_deg'], axis['tilt_deg']
    north = nearest(_pole_at(psi, tilt))
    south = nearest(_pole_at(psi, tilt, north=False))
    following = None
    period = axis['period_years']
    if period > 0.0 and fixed.size:
        steps = np.arange(1, POLE_SEARCH_STEPS + 1)
        # The pole goes on round the way this planet wobbles.
        turns = np.radians(psi + axis.get('sense', 1.0) * 360.0 * steps / POLE_SEARCH_STEPS)
        poles = np.stack([math.sin(math.radians(tilt)) * np.sin(turns),
                          math.sin(math.radians(tilt)) * np.cos(turns),
                          np.full(turns.shape, math.cos(math.radians(tilt)))], -1)
        close = (poles @ fixed.T) >= limit
        current = None if north is None else north['id']
        for step, row in zip(steps, close):
            hits = [int(i) for i in np.flatnonzero(row)
                    if (int(bright[i]) if ids is None else ids[int(bright[i])]) != current]
            if hits:
                index = hits[0]
                following = {**star(index, poles[step - 1]),
                             'years_from_now': round(period * step / POLE_SEARCH_STEPS)}
                break
    return dict(precession_deg=round(psi, 3), cone_half_angle_deg=round(tilt, 3),
                period_years=round(period, 3), north_star=north, south_star=south,
                next_north_star=following)


def _turn(cfg, sun, clock_fraction, time=None):
    """How far the planet has turned: local noon on the prime meridian at
    half past each day's start.

    A day is the solar day, so the planet's turn follows the sun. A 3:2
    world's day is its spin instead (its sun takes two orbits to come back,
    world/orbit.py solar_day_hours): it turns once a local day against the
    stars, from where the sun stood at the year's start, and its sun drifts
    across its sky a third of the way each spin.
    """
    spin = rotation_sign(cfg) * 2 * np.pi
    if (time is not None and getattr(cfg, 'spin_orbit_resonance', 'none') == '3:2'
            and not getattr(cfg, 'exomoon_enabled', False)):
        start = solar_longitude(0., cfg.year_length_days, cfg.orbital_eccentricity,
                                _phase(cfg))
        tilt = math.radians(_effective_tilt(cfg))
        first = equatorial(np.array([math.cos(start), math.sin(start), 0.]), tilt)
        return math.atan2(first[1], first[0]) + spin * (float(time) - .5)
    return math.atan2(sun[1], sun[0]) + spin * (clock_fraction - .5)


def _phase(cfg):
    from .orbit import precessed_periapsis_phase_deg
    return precessed_periapsis_phase_deg(cfg)


def _effective_tilt(cfg):
    from .orbit import effective_obliquity
    return effective_obliquity(cfg.axial_tilt_deg)


def _star_direction(cfg, sun, clock_fraction, time=None):
    """The planet's rotation angle and the substellar direction in its frame."""
    theta = _turn(cfg, sun, clock_fraction, time)
    if cfg.illumination_mode == 'fixed':
        return theta, unit(cfg.substellar_lat_deg, cfg.substellar_lon_deg)
    return theta, rz(sun, -theta)


def sun_direction(cfg, setup, day, hour):
    """The substellar direction (a unit vector in the planet's own frame) on
    ``day`` at ``hour`` of local solar time on the prime meridian.

    The same geometry ``view`` places the sun by for an observer at
    longitude 0, so the Satellite look's night side and this explorer's
    daylight agree. ``cfg`` and ``setup`` are ``_saved_sky``'s.
    """
    clock_fraction = float(hour) / cfg.day_length_hours
    sun = bodies(cfg, setup, float(day) + clock_fraction)[0]
    return _star_direction(cfg, sun, clock_fraction, float(day) + clock_fraction)[1]


def saved_sky(world_dir):
    """The saved world's config, with its recorded orbit and light, and its
    sky setup: what ``sun_direction`` reads."""
    return _saved_sky(world_dir)


def _overview_grid():
    """The overview's latitudes (a column) and longitudes (a row)."""
    h, w = OVERVIEW_SHAPE
    la = 90 - (np.arange(h) + .5) * 180 / h
    lo = -180 + (np.arange(w) + .5) * 360 / w
    return la[:, None], lo[None, :]


def _disc_grid(disc):
    """A disc world's overview: its hidden globe's latitude and longitude
    under each pixel of the disc laid flat (rows down the map), and the
    plane's km, as world/disc_worlds.py ``candidate`` draws it."""
    from .disc_worlds import FRAME_PAST_RIM
    from .region_worlds import inverse_laea
    half = float(disc["rim_km"]) * FRAME_PAST_RIM
    t = ((np.arange(DISC_PIXELS) + .5) / DISC_PIXELS - .5) * 2 * half
    gx, gy = np.meshgrid(t, -t)
    la, lo = inverse_laea(90., 0., gx, gy, float(disc["globe_radius_km"]))
    return la, lo, gx, gy, half


def _surface(cfg, setup, layer, sun_geo, fixed, la=None, lo=None):
    """The overview grid and its painted daylight, polar, aurora or impact
    layer: the whole world, or the latitudes ``la`` and longitudes ``lo``
    of a disc's pixels. A disc's sun stands over its climate's latitudes
    (world/disc_shape.py climate_lat_deg), so its day and night fall where
    its climate has them."""
    from .disc_shape import climate_lat_deg
    from .exomoon import enabled as is_exomoon, ground_light
    if la is None:
        la, lo = _overview_grid()
    h, w = np.broadcast_shapes(np.shape(la), np.shape(lo))
    xyz = unit(la, lo)
    sun_at = climate_lat_deg(la, cfg)
    lit_xyz = xyz if sun_at is la else unit(sun_at, lo)
    elevation = np.rad2deg(np.arcsin(np.clip(np.sum(lit_xyz * sun_geo, axis=-1), -1, 1)))
    # A moon's daylight goes out while its host eclipses the sun, and its
    # near side's night is lit by the host's phase (world/exomoon.py).
    seen = ground_light(cfg, xyz, sun_geo, elevation)[0] if is_exomoon(cfg) else elevation
    # Geometric horizon without refraction; result in local hours.
    dec = math.asin(float(sun_geo[2]))
    daylight = daylight_hours(np.deg2rad(sun_at), dec, cfg.day_length_hours)
    if fixed:
        daylight = np.where(elevation > 0, cfg.day_length_hours, 0.)
    rgb = np.zeros((h, w, 3), dtype=float)
    rgb[:] = NIGHT_RGB
    if layer == 'daylight':
        rgb += daylight_share(seen)[..., None] * np.array([150, 165, 140])
    if layer == 'polar':
        rgb[:] = (95, 105, 120)
        rgb[np.broadcast_to(daylight <= 1e-7, (h, w))] = (7, 12, 32)
        rgb[np.broadcast_to(daylight >= cfg.day_length_hours - 1e-7, (h, w))] = (255, 231, 139)
    if layer == 'aurora':
        ring = aurora_oval_of(setup)
        magnetic = unit(ring['magnetic_lat'], ring['magnetic_lon'])
        mlat = np.rad2deg(np.arcsin(np.clip(np.sum(xyz * magnetic, axis=-1), -1, 1)))
        oval = np.exp(-((np.abs(mlat) - ring['magnetic_latitude_deg'])
                        / ring['half_width_deg']) ** 2)
        oval *= np.clip(-elevation / 12, 0, 1)
        rgb += oval[..., None] * np.array([65, 220, 170])
    if layer == 'impacts':
        for impact in setup['impacts']:
            distance = np.arccos(np.clip(np.sum(xyz * unit(impact['lat'], impact['lon']), axis=-1),
                                         -1, 1)) * cfg.radius_km
            rgb[distance <= impact['radius_km']] = (236, 153, 70)
    return rgb, xyz * cfg.radius_km, elevation, dec, seen


#: The overview's night, under every layer that paints the dark.
NIGHT_RGB = (12, 22, 40)


def daylight_share(elevation_deg):
    """How lit the ground is (0-1) with the sun ``elevation_deg`` above
    its horizon: nothing at the end of nautical twilight (12° below), full
    once the sun is two dozen degrees up."""
    return np.clip((np.asarray(elevation_deg, dtype=float) + 12.0) / 36.0, 0.0, 1.0)


def _lit_ground(world_dir, seen, shape):
    """Day & night over the world's own ground: the Satellite look's
    colours (world/satellite.py) of land and sea, lit as the sun stands,
    falling through twilight to the overview's night. Before, the lit
    side was one pale grey-green and the land only a lighter shade of
    it."""
    from .grid_sampling import box_grid
    from .satellite import native_inputs, sea_colour
    native = native_inputs(world_dir)
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as data:
        land = box_grid(np.asarray(data['land'], dtype=float), shape)
    ground = np.stack([box_grid(np.asarray(native['albedo'][..., c], dtype=float), shape)
                       for c in range(3)], axis=-1)
    sea = sea_colour(box_grid(np.asarray(native['sea_floor'], dtype=float), shape),
                     box_grid(np.asarray(native['warmth'], dtype=float), shape))
    colour = ground * land[..., None] + sea * (1.0 - land[..., None])
    light = daylight_share(seen)[..., None]
    night = np.array(NIGHT_RGB, dtype=float)
    return night + (colour * 1.08 - night) * light


def _moon_report(cfg, moon, pos, sun_geo, sun_position, dist, star_radius, local_observer,
                 lat, lon):
    """Phase, brightness, position and eclipses of one moon from the observer."""
    direction, distance = local_angles(pos, local_observer)
    phase_angle = math.acos(float(np.clip(
        np.dot(-pos, sun_position - pos)
        / max(np.linalg.norm(pos) * np.linalg.norm(sun_position - pos), 1e-12), -1, 1)))
    lit_fraction = (1 + math.cos(phase_angle)) / 2
    reflection = (math.sin(phase_angle) + (math.pi - phase_angle) * math.cos(phase_angle)) / math.pi
    flux = (cfg.star_luminosity_solar * moon['albedo'] * max(reflection, 1e-15)
            * moon['radius_km'] ** 2 / ((dist / AU_KM) ** 2 * float(distance) ** 2))
    magnitude = -26.74 - 2.5 * math.log10(max(flux, 1e-30))
    altitude = math.degrees(math.asin(float(np.clip(
        np.dot(direction, local_observer / cfg.radius_km), -1, 1))))
    shadow_distance = np.linalg.norm(pos - np.dot(pos, sun_geo) * sun_geo)
    umbra = max(0., cfg.radius_km - np.linalg.norm(pos) * (star_radius - cfg.radius_km) / dist)
    lunar = 'none'
    if np.dot(pos, sun_geo) < 0:
        lunar = ('total' if shadow_distance + moon['radius_km'] < umbra
                 else 'partial' if shadow_distance < umbra + moon['radius_km'] else 'none')
    east = unit(0, lon + 90)
    local_eclipse = eclipse_class(local_observer, sun_position, star_radius, pos, moon['radius_km'])
    return dict(
        name=moon['name'], illuminated_fraction=round(lit_fraction, 4),
        altitude_deg=round(altitude, 2),
        azimuth=float(np.arctan2(np.dot(direction, east),
                                 np.dot(direction, np.cross(unit(lat, lon), east)))),
        angular_diameter_deg=round(math.degrees(
            2 * math.asin(min(1, moon['radius_km'] / float(distance)))), 4),
        period_local_days=round(moon['period'], 4), lunar_eclipse=lunar,
        apparent_magnitude=round(magnitude, 2),
        local_solar_eclipse=['none', 'partial', 'annular', 'total'][int(local_eclipse)])


def _host_body(cfg, theta):
    """A moon's giant host as one more body, or None for a planet.

    Host-locked, it stands still in the moon's own frame, over the
    sub-host point on the equator at its orbit's distance; the frame turns
    by ``theta``, so its position in the sky's frame turns with it. Its
    phases then come round once a local day, and it eclipses the sun at the
    near side's noon.
    """
    from .exomoon import enabled, sky_host
    if not enabled(cfg):
        return None
    body = sky_host(cfg)
    fixed = unit(0.0, body['sub_host_lon_deg']) * body['distance_km']
    return dict(name=body['name'], radius_km=body['radius_km'],
                distance_km=body['distance_km'], albedo=body['albedo'],
                period=1.0, position=rz(fixed, theta), host=body)


def _host_report(cfg, report):
    """The host's reading: where it hangs, its phase and its eclipses."""
    from .exomoon import describe, notes_for
    facts = describe(cfg)
    report = dict(report, lunar_eclipse='none', fixed_in_sky=True)
    report.update(
        kind=facts['host']['kind'],
        visible=bool(report.get('altitude_deg', -90) > 0),
        eclipses=facts['eclipses'], plausibility=facts['plausibility'],
        notes=notes_for(facts))
    return report


#: What the host's sky does not do; said beside LIMITS for a moon.
HOST_LIMITS = ('Giant host: host-locked, fixed over the near side on the equator; eclipses use a '
               'cylindrical shadow without penumbra, and the host\'s reflected light is drawn on '
               'Day and night as the twilight that would light the ground as much. '
               'These are approximations.')


def _moons(cfg, moons, theta, observer, sun_geo, sun_position, dist, star_radius, lat, lon):
    """Every moon's report, and the overview's eclipse classes."""
    eclipse = np.zeros(observer.shape[:-1], dtype=np.uint8)
    reports = []
    local_observer = unit(lat, lon) * cfg.radius_km
    for moon in moons:
        pos = rz(moon['position'], -theta)
        if (moon['distance_km'] <= cfg.radius_km + moon['radius_km']
                or np.linalg.norm(pos - sun_position) <= star_radius + moon['radius_km']):
            reports.append(dict(name=moon['name'], geometry_available=False,
                                note='Intersecting bodies; phase, brightness and eclipse '
                                     'geometry unavailable'))
            continue
        # Fixed stellar direction remains authored; circular moon geometry is still explicit.
        code = eclipse_class(observer, sun_position, star_radius, pos, moon['radius_km'])
        eclipse = np.maximum(eclipse, code)
        reports.append(_moon_report(cfg, moon, pos, sun_geo, sun_position, dist, star_radius,
                                    local_observer, lat, lon))
    return eclipse, reports


def _eclipse_tracks(cfg, setup, time, clock_fraction, fixed, star_radius):
    """Central shadow tracks over +/-0.2 local days.

    Exact central shadow-ray/sphere intersection in the declared circular
    model. This avoids a one-degree raster falsely losing a narrow
    total/annular centre line.
    """
    tracks = []
    for offset in np.linspace(-.2, .2, 49):
        sun, dist, moons, *_ = bodies(cfg, setup, time + offset)
        angle = _turn(cfg, sun, clock_fraction + offset, time + offset)
        sun = unit(cfg.substellar_lat_deg, cfg.substellar_lon_deg) if fixed else rz(sun, -angle)
        for i, moon in enumerate(moons):
            pos = rz(moon['position'], -angle)
            ray = pos - sun * dist
            if (moon['distance_km'] <= cfg.radius_km + moon['radius_km']
                    or np.linalg.norm(ray) <= star_radius + moon['radius_km']):
                continue
            ray /= np.linalg.norm(ray)
            dot = float(np.dot(pos, ray))
            disc = dot * dot - (float(np.dot(pos, pos)) - cfg.radius_km ** 2)
            if disc < 0:
                continue
            distance = -dot - math.sqrt(disc)
            if distance < 0:
                continue
            surface = pos + distance * ray
            tracks.append(dict(moon=i, offset_local_days=round(float(offset), 5),
                               lat=math.degrees(math.asin(float(surface[2] / cfg.radius_km))),
                               lon=math.degrees(math.atan2(surface[1], surface[0]))))
    return tracks


def _elongation_extremes(cfg, setup, year, step=0.1):
    """The dominant moon's conjunctions and oppositions in a year: the days
    its angle from the sun is least (new moon) and greatest (full moon),
    found on a coarse walk and refined (as place_almanac finds them)."""
    def elongation(day):
        sun, _dist, moons, *_rest = bodies(cfg, setup, day)
        moon = moons[0]['position']
        moon = moon / np.linalg.norm(moon)
        return math.degrees(math.acos(float(np.clip(np.dot(sun, moon), -1.0, 1.0))))

    samples = np.arange(0.0, year + step, step)
    values = np.array([elongation(day) for day in samples])
    found = []
    for index in range(1, len(samples) - 1):
        low = values[index] <= values[index - 1] and values[index] < values[index + 1]
        high = values[index] >= values[index - 1] and values[index] > values[index + 1]
        if not (low or high):
            continue
        a, b = samples[index - 1], samples[index + 1]
        for _ in range(30):
            m1, m2 = a + (b - a) / 3.0, b - (b - a) / 3.0
            worse = (elongation(m1) > elongation(m2)) if low else (elongation(m1) < elongation(m2))
            if worse:
                a = m1
            else:
                b = m2
        moment = (a + b) / 2.0
        if moment < year:
            found.append(('new' if low else 'full', float(moment)))
    return found


def _central_kind(cfg, setup, moment, point, star_radius):
    """Total or annular where the shadow's axis meets the ground."""
    sun, dist, moons, *_rest = bodies(cfg, setup, moment)
    fraction = moment - math.floor(moment)
    angle = _turn(cfg, sun, fraction, moment)
    sun = rz(sun, -angle)
    moon = rz(moons[0]['position'], -angle)
    observer = unit(point['lat'], point['lon']) * cfg.radius_km
    code = int(eclipse_class(observer, sun * dist, star_radius, moon, moons[0]['radius_km']))
    return 'solar_total' if code == 3 else 'solar_annular' if code == 2 else 'solar_partial'


def _has_solstice_calendar(cfg):
    return cfg.world_shape == 'globe' and cfg.illumination_mode != 'fixed'


def _authored_eclipse(cfg, setup):
    # Canon date and calculated shadow geometry are independent.

    hemisphere = setup['solstice_eclipse']
    if not _has_solstice_calendar(cfg) or hemisphere == 'none':
        return None
    from .calendar import day_for_solar_longitude

    day = day_for_solar_longitude(SOLSTICE_LONGITUDES[hemisphere], cfg.year_length_days,
                                  cfg.orbital_eccentricity, _phase(cfg))
    return {'hemisphere': hemisphere, 'day': math.floor(day)}


@functools.lru_cache(maxsize=8)
def _eclipse_calendar(world_dir, stamp):
    cfg, setup = _saved_sky(world_dir)
    year = float(cfg.year_length_days)
    out = {'events': [], 'year_days': year, 'day_hours': float(cfg.day_length_hours)}
    if cfg.illumination_mode == 'fixed' or not cfg.moon_mass_lunar or cfg.moon_mass_lunar <= 0:
        return out
    star_radius = setup['star_radius_solar'] * SUN_RADIUS_KM
    moon_radius = float(setup['primary_radius_km'])
    for phase, moment in _elongation_extremes(cfg, setup, year):
        if phase == 'new':
            fraction = moment - math.floor(moment)
            track = [row for row in _eclipse_tracks(cfg, setup, moment, fraction, False, star_radius)
                     if row['moon'] == 0]
            if not track:
                continue
            middle = track[len(track) // 2]
            out['events'].append(dict(
                kind=_central_kind(cfg, setup, moment + middle['offset_local_days'], middle,
                                   star_radius),
                moment=round(moment + middle['offset_local_days'], 4),
                at=dict(lat=round(middle['lat'], 2), lon=round(middle['lon'], 2)),
                track=[dict(lat=round(row['lat'], 2), lon=round(row['lon'], 2)) for row in track]))
            continue
        # A lunar eclipse: the moon in the planet's shadow, seen from the
        # whole night side; the place under the moon sees it highest.
        sun, dist, moons, *_rest = bodies(cfg, setup, moment)
        pos = moons[0]['position']
        shadow = float(np.linalg.norm(pos - np.dot(pos, sun) * sun))
        umbra = max(0.0, float(cfg.radius_km)
                    - float(np.linalg.norm(pos)) * (star_radius - float(cfg.radius_km)) / dist)
        if np.dot(pos, sun) >= 0 or shadow >= umbra + moon_radius:
            continue
        fraction = moment - math.floor(moment)
        angle = _turn(cfg, sun, fraction, moment)
        under = rz(pos, -angle)
        under = under / np.linalg.norm(under)
        out['events'].append(dict(
            kind='lunar_total' if shadow + moon_radius < umbra else 'lunar_partial',
            moment=round(moment, 4),
            at=dict(lat=round(math.degrees(math.asin(float(np.clip(under[2], -1, 1)))), 2),
                    lon=round(math.degrees(math.atan2(under[1], under[0])), 2)),
            track=[]))
    return out


def eclipse_calendar(world_dir):
    """The year's central solar eclipses, with their tracks, and its lunar
    eclipses, each with where it is seen best and that place's day and
    local hour, so the explorer can show it."""
    from .grid_for import is_flat
    if is_flat(world_dir):
        return {"events": [], "note": "The flat world's light model has no eclipsing bodies."}
    stamp = revision(world_dir)
    found = _eclipse_calendar(str(world_dir), stamp)
    cfg, setup = _saved_sky(world_dir)
    sign = rotation_sign(cfg)
    events = []
    for row in found['events']:
        # The explorer's clock: time = day + hour / day length - sign * lon / 360.
        local = row['moment'] + sign * row['at']['lon'] / 360.0
        day = int(math.floor(local)) % max(1, int(math.ceil(found['year_days'])))
        hour = (local - math.floor(local)) * found['day_hours']
        events.append({**row, 'day': day, 'hour': round(hour, 3)})
    return {'events': events, 'authored_eclipse': _authored_eclipse(cfg, setup),
            'note': ('Central eclipses of the dominant moon, from the explorer\'s circular '
                     'orbits; partial-only eclipses of the sun are not listed.')}


def _overview_png(world_dir, rgb, setup, layer, lat, lon, tracks, moon_count, disc=None,
                  grid=None, radius_km=6371.0, year_tracks=()):
    """The painted layer over the saved land, with its marks, as PNG bytes:
    the whole world, or a disc world's disc with its Edge (``grid`` its
    :func:`_disc_grid`). ``year_tracks`` are the year's central eclipse
    paths (:func:`eclipse_calendar`), drawn faint under this moment's."""
    from PIL import Image, ImageDraw
    from .grid_sampling import box_grid
    h, w = rgb.shape[:2]
    # Surface context drawn without opening or rewriting any project map.
    with np.load(Path(world_dir) / 'world_data.npz', allow_pickle=False) as data:
        if disc is None:
            land = box_grid(data['land'].astype(float), (h, w))
        else:
            from .region_worlds import sample_global
            land = sample_global(data['land'].astype(float), grid[0], grid[1])
    # Lightened by the share of each pixel that is land, so a coast is drawn
    # as smoothly as the overview allows rather than in whole-pixel steps.
    rgb *= 1 + .22 * np.clip(land, 0, 1)[..., None]
    if disc is None:
        def place(la, lo):
            return (lo + 180) % 360 / 360 * w, np.clip((90 - la) / 180 * h, 0, h - 1)
    else:
        # The disc laid flat, its Edge drawn past the rim.
        from .disc_worlds import edge_paint, plane_km
        half = grid[4]
        rgb = edge_paint(rgb, grid[2], grid[3], disc, 2 * half / w)

        def place(la, lo):
            x, y = plane_km(disc, la, lo)
            return (float(x) + half) / (2 * half) * w, (half - float(y)) / (2 * half) * h
    image = Image.fromarray(np.uint8(np.clip(rgb, 0, 255)))
    draw = ImageDraw.Draw(image)
    if layer == 'impacts':
        # A 25 km footprint is subpixel on this overview. Mark its centre
        # separately instead of enlarging the physical footprint silently.
        for impact in setup['impacts']:
            x, y = place(impact['lat'], impact['lon'])
            draw.line((x - 2, y, x + 2, y), fill='#ffe4ac', width=1)
            draw.line((x, y - 2, x, y + 2), fill='#ffe4ac', width=1)
    if layer == 'craters':
        # The world's impact history (world/impact_history.py): each listed
        # crater at its place, as wide as it is where the overview can show
        # that, coloured by how worn it is; a crater under the sea is a
        # ring without a centre.
        from .impact_history import impact_history
        km_per_px = (2 * grid[4] / w) if disc is not None else math.pi * radius_km / h
        for crater in reversed(impact_history(world_dir)['craters']):
            x, y = place(crater['lat'], crater['lon'])
            r = max(1.5, crater['diameter_km'] / 2 / km_per_px)
            # Exposed ejecta brightens only a resolved land crater. The
            # discrete inventory ring remains legible below this scale.
            physical_radius = crater['diameter_km'] / (2 * km_per_px)
            if physical_radius >= 1 and crater['exposed_ejecta_contrast'] > 0:
                halo = 1.5 * physical_radius
                ejecta = ImageDraw.Draw(image, 'RGBA')
                opacity = round(60 * crater['exposed_ejecta_contrast'])
                for centre in ((x,) if disc is not None else (x - w, x, x + w)):
                    ejecta.ellipse((centre-halo, y-halo, centre+halo, y+halo),
                                   outline=(245, 234, 205, opacity),
                                   width=max(1, round(halo - physical_radius)))
            colour = CRATER_COLOURS[crater['state']]
            draw.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=1)
            if not crater['sea']:
                draw.point((x, y), fill=colour)
    # Every central eclipse of the year at once, as a season map draws every
    # storm: faint, under the moment shown, not joined across the map's edge.
    for track in year_tracks:
        previous = None
        for point in track:
            xy = place(point['lat'], point['lon'])
            if previous and (disc is not None or abs(point['lon'] - previous[0]['lon']) < 180):
                draw.line((previous[1], xy), fill=YEAR_TRACK_COLOUR, width=1)
            previous = (point, xy)
    # The selected observer remains visible even in the unlit hemisphere.
    x, y = place(lat, lon)
    draw.ellipse((x - 2, y - 2, x + 2, y + 2), outline='#ffffff', width=1)
    for i in range(moon_count if tracks else 0):
        previous = None
        for point in (p for p in tracks if p['moon'] == i):
            xy = (place(point['lat'], point['lon']) if disc is not None
                  else ((point['lon'] + 180) / 360 * w, (90 - point['lat']) / 180 * h))
            # A track crossing the world map's edge is not joined across it;
            # a disc has no such edge.
            if (previous and (disc is not None or abs(point['lon'] - previous[0]['lon']) < 180)
                    and point['offset_local_days'] - previous[0]['offset_local_days'] < .02):
                draw.line((previous[1], xy), fill='#faf0ae', width=1)
            previous = (point, xy)
    buf = io.BytesIO()
    image.save(buf, format='PNG')
    return buf.getvalue()


#: The year's eclipse paths on the eclipse overview (the sky key's swatch).
YEAR_TRACK_COLOUR = '#c9a35a'


#: How many of the brightest stars anchor a named figure (_star_chart).
FIGURE_COUNT = 12


@functools.lru_cache(maxsize=16)
def _figure_names(world_dir, seed, stamp):
    """Names for the sky's figures in the world's own tongues, as its storms
    are named (weather_events.StormNamer): figures of people, as the
    constellations of a sky so often are. Plain counts on a world without
    tongues."""
    from .weather_events import StormNamer
    namer = StormNamer(world_dir, seed)
    try:
        return tuple(namer.compose_name(index, "person") or f'Figure {index + 1}'
                     for index in range(FIGURE_COUNT))
    finally:
        namer.close()


#: What the brightest stars are called for, brightest first: (the words a
#: name means, then other words it may mean instead, and the English said
#: only by a world with no tongue to say it in).
STAR_MEANINGS = (
    (("bright", "eye"), ("bright",), "Bright Eye"),
    (("cold", "star"), ("cold",), "Cold Star"),
    (("red", "watch"), ("red", "eye"), "Red Watcher"),
    (("guide", "star"), ("road", "star"), "Guide Star"),
    (("white", "fire"), ("white",), "White Fire"),
    (("wolf", "eye"), ("wolf",), "Wolf's Eye"),
    (("sea", "star"), ("sea", "light"), "Sea Star"),
    (("dawn", "star"), ("dawn",), "Dawn Star"),
    (("lamp",), ("light", "high"), "Lamp"),
    (("crown", "star"), ("crown",), "Crown Star"),
    (("spear",), ("sword",), "Spear"),
    (("far", "road"), ("wander",), "Wanderer"),
)


@functools.lru_cache(maxsize=16)
def _star_names(world_dir, seed, stamp):
    """Names for the brightest stars made from what they mean (the bright
    eye, the cold star) in the tongue most of the world's peoples speak, the
    way the cultures' months are made (world/calendar_designer.py): each a
    ``{name, meaning}``."""
    from collections import Counter
    from .calendar_designer import _Namer, cultures
    spoken = Counter(row["language"] for row in cultures(world_dir) if row.get("language"))
    tongue = spoken.most_common(1)[0][0] if spoken else None
    with _Namer(world_dir, tongue, ("stars", int(seed))) as namer:
        return tuple(namer.word(list(words), english, list(others))
                     for words, others, english in STAR_MEANINGS)


def named_setup(world_dir, cfg, setup):
    """The setup with every figure the author has not named given a name
    in the world's tongues, and its brightest stars named by what they mean."""
    names = list(setup.get('constellation_names') or [])
    names_file = Path(world_dir) / 'world_names.generated.json'
    stamp = names_file.stat().st_mtime_ns if names_file.exists() else 0
    seed = int(cfg.seed or 0) + int(setup.get('star_seed') or 0)
    stars = [dict(row) for row in _star_names(str(world_dir), seed, stamp)]
    if len(names) >= FIGURE_COUNT:
        return {**setup, 'star_names': stars}
    found = _figure_names(str(world_dir), seed, stamp)
    return {**setup, 'constellation_names': names + list(found[len(names):]), 'star_names': stars}


def _catalogue_stars(cfg, setup):
    """The fictional catalogue's year-0 directions and magnitudes."""
    rng = np.random.default_rng((int(cfg.seed) + setup['star_seed'] + 7283) % (2 ** 64))
    stars = unit(np.rad2deg(np.arcsin(rng.uniform(-1, 1, STAR_COUNT))),
                 rng.uniform(-180, 180, STAR_COUNT))
    mags = 6.5 * np.sqrt(rng.random(STAR_COUNT))
    return stars, mags


def generated_sky(cfg, setup):
    """The catalogue's own stars and figures, before the author's edits
    (world/sky_constellations.py): its year-0 ``vectors`` and ``magnitudes``,
    a star's id its row; twelve ``figures`` joined through the brightest
    stars, each ``{index, name, anchor, edges}``; and the ``named`` stars.
    The figures and names are the generated catalogue's, so an author's
    brighter or fainter star leaves them where they were."""
    stars, mags = _catalogue_stars(cfg, setup)
    bright = np.argsort(mags)[:60]
    # The brightest stars by name, brightest first (named_setup).
    named = {int(star): row for star, row in zip(bright, setup.get('star_names') or [])}
    figures = []
    names = setup['constellation_names']
    for i, anchor in enumerate(bright[:FIGURE_COUNT]):
        nearest = [int(k) for k in bright[np.argsort(-(stars[bright] @ stars[anchor]))[1:5]]
                   if stars[k] @ stars[anchor] > .7]
        figures.append(dict(index=i, name=names[i] if i < len(names) else f'Figure {i + 1}',
                            anchor=int(anchor), edges=[[int(anchor), k] for k in nearest]))
    return dict(vectors=stars, magnitudes=mags, named=named, figures=figures)


def authored_sky(cfg, setup, edits=None):
    """The sky the author sees: the generated one with their edits over it."""
    from .sky_constellations import merge
    return merge(generated_sky(cfg, setup), edits)


def _star_chart(cfg, setup, theta, lat, lon, axis=None, edits=None, nearby_dir=None):
    """The fictional catalogue, the stars above the observer and their figures.

    With ``axis`` (``axis_of``) the stars stand where the wobble has turned
    the sky in the simulated year; the figures keep their stars. ``edits``
    are the author's (world/sky_constellations.py read).
    """
    sky_now = authored_sky(cfg, setup, edits)
    if nearby_dir is not None:
        from .stellar_neighbourhood import overlay
        overlay(nearby_dir, cfg, setup, sky_now)
    ids, mags, colours = sky_now['ids'], sky_now['magnitudes'], sky_now['colours']
    stars = precessed_stars(sky_now['vectors'], axis)
    sky = rz(stars, -theta)
    zenith = unit(lat, lon)
    east = unit(0, lon + 90)
    north = np.cross(zenith, east)
    alt = np.arcsin(np.clip(sky @ zenith, -1, 1))
    az = np.arctan2(sky @ east, sky @ north)
    named = sky_now['named']

    def called(i):
        row = named.get(ids[i])
        out = dict(name=row['name'], meaning=row['meaning']) if row else {}
        if row and row.get('nearby'):
            out['nearby'] = True
        if colours[i]:
            out['colour'] = colours[i]
        if not isinstance(ids[i], int):
            out['author'] = True
        return out

    points = [dict(id=ids[i], azimuth=round(float(a), 6), altitude=round(float(b), 6),
                   magnitude=round(float(m), 2), **called(i))
              for i, (a, b, m) in enumerate(zip(az, alt, mags)) if b > 0]
    constellations = [dict(id=figure['id'], name=figure['name'], edges=figure['edges'],
                           **({'colour': figure['colour']} if figure.get('colour') else {}))
                      for figure in sky_now['figures']]
    catalogue = [dict(id=ids[i], ra_deg=round(math.degrees(math.atan2(s[1], s[0])) % 360, 6),
                      declination_deg=round(math.degrees(math.asin(s[2])), 6),
                      magnitude=round(float(mags[i]), 2), **called(i))
                 for i, s in enumerate(stars)]
    return points, constellations, catalogue, zenith


def _local_direction(delta, tilt, theta, lat, lon):
    """An orbit-frame direction as the observer's altitude (degrees) and
    azimuth (radians, from north through east)."""
    direction = rz(equatorial(np.asarray(delta, dtype=float) / np.linalg.norm(delta), tilt), -theta)
    zenith = unit(lat, lon)
    east = unit(0, lon + 90)
    north = np.cross(zenith, east)
    return (round(math.degrees(math.asin(float(np.clip(np.dot(direction, zenith), -1, 1)))), 2),
            float(math.atan2(float(np.dot(direction, east)), float(np.dot(direction, north)))))


def _companions(cfg, setup, time, solar_lon, dist, tilt=None, theta=None, lat=0., lon=0.):
    """Companion planets: circular coplanar test bodies and Lambert reflection.

    With the sky's turn (``tilt`` and ``theta``) each also says where it
    stands for the observer, so the night-sky chart can draw it.
    """
    from .planetary_system import DEFAULT_PLANET_COLOURS, sibling_period_local_days
    from .orrery_editor import visual_config
    cfg = visual_config(cfg, setup)
    companions = []
    home = np.array([-math.cos(solar_lon), -math.sin(solar_lon), 0.]) * dist
    for index, body in enumerate(setup['planets']):
        period = sibling_period_local_days(cfg, body['distance_au'], body.get('mass_earth', 0))
        a = 2 * np.pi * time / period + math.radians(body['phase_deg'])
        p = np.array([math.cos(a), math.sin(a), 0.]) * body['distance_au'] * AU_KM
        delta = p - home
        delta_length = float(np.linalg.norm(delta))
        if delta_length < cfg.radius_km + body['radius_earth'] * EARTH_RADIUS_KM:
            companions.append(dict(name=body['name'],
                                   warning='Overlapping orbit position; brightness unavailable'))
            continue
        alpha = math.acos(float(np.clip(np.dot(-p, -delta) / (np.linalg.norm(p) * delta_length),
                                        -1, 1)))
        lambert = (math.sin(alpha) + (math.pi - alpha) * math.cos(alpha)) / math.pi
        ratio = (body['albedo'] * max(lambert, 1e-15) * (body['radius_earth'] * EARTH_RADIUS_KM) ** 2
                 * dist ** 2 / (np.linalg.norm(p) ** 2 * delta_length ** 2))
        mag = (-26.74 - 2.5 * math.log10(cfg.star_luminosity_solar / (dist / AU_KM) ** 2)
               - 2.5 * math.log10(max(ratio, 1e-30)))
        row = dict(name=body['name'], apparent_magnitude=round(mag, 2),
                   distance_au=round(delta_length / AU_KM, 4),
                   phase_fraction=round((1 + math.cos(alpha)) / 2, 4))
        if tilt is not None and theta is not None:
            row['altitude_deg'], row['azimuth'] = _local_direction(delta, tilt, theta, lat, lon)
            row['colour'] = body.get('colour') or DEFAULT_PLANET_COLOURS[index % len(DEFAULT_PLANET_COLOURS)]
        companions.append(row)
    return companions


def _system_sky(cfg, time, solar_lon, dist, tilt, theta, lat, lon):
    """The rings across the observer's sky and the second star where it
    stands (world/planetary_system.py); empty for a world with neither."""
    from .planetary_system import (apparent_magnitude, ring_arc, ring_normal, rings,
                                   star_system, suns_from_planet)
    out = {}
    spec = rings(cfg)
    if spec is not None and cfg.illumination_mode != 'fixed':
        # The ring's normal and the sun in the planet's own turning frame,
        # where the observer stands still.
        normal = rz(ring_normal(spec['tilt_deg']), -theta)
        sun = rz(equatorial(np.array([math.cos(solar_lon), math.sin(solar_lon), 0.]), tilt), -theta)
        zenith = unit(lat, lon)
        east = unit(0, lon + 90)
        out['rings'] = ring_arc(spec, normal, zenith, zenith, np.cross(zenith, east), east, sun)
    if star_system(cfg) != 'single':
        suns = []
        for star in suns_from_planet(cfg, solar_lon, time, dist / AU_KM)[1:]:
            altitude, azimuth = _local_direction(star['direction'], tilt, theta, lat, lon)
            flux = star['luminosity_solar'] / max(star['distance_au'] ** 2, 1e-12)
            suns.append(dict(altitude_deg=altitude, azimuth=azimuth,
                             angular_diameter_deg=round(2 * star['angular_radius_deg'], 4),
                             apparent_magnitude=round(apparent_magnitude(flux), 2),
                             share_of_light=round(flux / max(
                                 flux + cfg.star_luminosity_solar / (dist / AU_KM) ** 2, 1e-30), 4)))
        out['second_suns'] = suns
        out['star_system'] = star_system(cfg)
    return out


def view(world_dir, *, day=0, hour=0, lat=0, lon=0, layer='daylight', neighbours=False):
    from .grid_for import is_flat
    if is_flat(world_dir):
        from .flat_observatory import view as flat_view
        return flat_view(world_dir, day=day, hour=hour, lat=lat, lon=lon, layer=layer)
    stamp = revision(world_dir)
    cfg, setup = _saved_sky(world_dir)
    day = number(day, 0, cfg.year_length_days - 1e-9, 'day')
    hour = number(hour, 0, cfg.day_length_hours, 'local hour')
    lat = number(lat, -90, 90, 'latitude')
    lon = number(lon, -180, 180, 'longitude')
    if layer not in LAYERS:
        raise ValueError('Unknown sky layer')
    # Local solar clock at the selected observer: midnight=0, noon=day/2.
    clock_fraction = hour / cfg.day_length_hours - rotation_sign(cfg) * lon / 360
    time = day + clock_fraction
    sun, dist, moons, mass, solar_lon, _tilt = bodies(cfg, setup, time)
    fixed = cfg.illumination_mode == 'fixed'
    theta, sun_geo = _star_direction(cfg, sun, clock_fraction, time)
    # A disc world's overview is the disc itself (world/disc_worlds.py).
    from .disc_worlds import disc_of
    disc = disc_of(str(world_dir))
    grid = _disc_grid(disc) if disc is not None else None
    rgb, observer, elevation, dec, seen = _surface(cfg, setup, layer, sun_geo, fixed,
                                                   *(grid[:2] if grid else ()))
    if layer == 'daylight' and disc is None:
        try:
            rgb = _lit_ground(world_dir, seen, rgb.shape[:2])
        except (OSError, KeyError, ValueError):
            pass                       # without the ground, the plain light
    sun_position = sun_geo * dist
    star_radius = setup['star_radius_solar'] * SUN_RADIUS_KM
    host = _host_body(cfg, theta)
    eclipse, reports = _moons(cfg, moons + ([host] if host else []), theta, observer,
                              sun_geo, sun_position, dist, star_radius, lat, lon)
    host_report = None
    if host:
        host_report = _host_report(cfg, reports.pop())
    tracks = []
    if layer == 'eclipse':
        rgb[:] = (35, 52, 66)
        rgb[elevation < 0] = (8, 14, 28)
        for code, color in [(1, (144, 123, 213)), (2, (241, 168, 64)), (3, (249, 239, 168))]:
            rgb[eclipse == code] = color
        tracks = _eclipse_tracks(cfg, setup, time, clock_fraction, fixed, star_radius)
    year_tracks = ()
    if layer == 'eclipse' and not fixed:
        year_tracks = [row['track'] for row in eclipse_calendar(world_dir)['events'] if row['track']]
    png = _overview_png(world_dir, rgb, setup, layer, lat, lon, tracks, len(moons),
                        disc=disc, grid=grid, radius_km=float(cfg.radius_km),
                        year_tracks=year_tracks)
    history = None
    if layer == 'craters':
        from .impact_history import impact_history
        found = impact_history(world_dir)
        history = {key: found[key] for key in ('total', 'under_sea', 'states', 'counted_from_km')}
        largest = found['craters'][0] if found['craters'] else None
        if largest:
            history['largest'] = largest
    axis = axis_of(world_dir, cfg)
    named = named_setup(world_dir, cfg, setup)
    from .sky_constellations import read as read_edits
    edits = read_edits(world_dir)
    points, constellations, catalogue, zenith = _star_chart(
        cfg, named, theta, lat, lon, axis, edits,
        world_dir if neighbours and layer == 'stars' and cfg.world_shape == 'globe' else None)
    epoch = authored_sky(cfg, named, edits)
    names = {row['id']: row['name'] for row in catalogue if row.get('name')}
    pole = celestial_pole(epoch['vectors'], epoch['magnitudes'], axis,
                          lambda i: {'name': names[i]} if i in names else {}, ids=epoch['ids'])
    companions = _companions(cfg, setup, time, solar_lon, dist, _tilt, theta, lat, lon)
    system_sky = {} if fixed else _system_sky(cfg, time, solar_lon, dist, _tilt, theta, lat, lon)
    if revision(world_dir) != stamp:
        raise StaleSky('Sky inputs changed while reading; reopen the explorer')
    suitability = screen(cfg, moons, mass)
    if host_report and not host_report['plausibility']['plausible']:
        suitability['warnings'].append(host_report['plausibility']['note'])
    if star_radius + cfg.radius_km >= dist:
        suitability['warnings'].append(
            'Star intersects the planetary orbit position; test-body sky is not physically viable')
    # The sun's bearing, so the chart can turn a phase disc's lit side to it.
    east = unit(0, lon + 90)
    sun_azimuth = math.atan2(float(np.dot(sun_geo, east)),
                             float(np.dot(sun_geo, np.cross(zenith, east))))
    # The observer's sun: on a disc, over its climate's latitude.
    from .disc_shape import climate_lat_deg
    sun_lat = float(climate_lat_deg(float(lat), cfg))
    sun_zenith = zenith if sun_lat == lat else unit(sun_lat, lon)
    from .orbit import solar_day_hours
    solar_day = solar_day_hours(cfg) or cfg.day_length_hours
    if fixed:
        local_daylight = cfg.day_length_hours if float(np.dot(sun_zenith, sun_geo)) > 0 else 0.
    else:
        # Hours of sun in a solar day: a 3:2 world's is two orbits long.
        local_daylight = round(float(daylight_hours(math.radians(sun_lat), dec,
                                                    solar_day)), 3)
    prime_day = (day + math.floor(clock_fraction)) % cfg.year_length_days
    prime_hour = (clock_fraction % 1.0) * cfg.day_length_hours
    return dict(
        schema_version=VERSION, revision=stamp, setup=setup, day=day, hour=hour,
        prime_day=prime_day, prime_hour=prime_hour,
        image='data:image/png;base64,' + base64.b64encode(png).decode(),
        stars=points, constellations=constellations, catalogue=catalogue,
        **({'meteor_streams': meteor_streams(cfg, solar_lon, _tilt, theta, zenith)}
           if layer == 'stars' else {}),
        moons=reports, planets=companions, screen=suitability, eclipse_tracks=tracks,
        moon_set=moon_set(cfg, setup),
        solstice_eclipse_available=_has_solstice_calendar(cfg),
        authored_eclipse=_authored_eclipse(cfg, setup),
        local_daylight_hours=local_daylight, day_length_hours=cfg.day_length_hours, still_sun=fixed,
        local_sun_altitude_deg=round(math.degrees(math.asin(float(np.clip(
            np.dot(sun_zenith, sun_geo), -1, 1)))), 2),
        local_sun_azimuth=round(sun_azimuth, 6),
        year_days=cfg.year_length_days,
        celestial_pole=pole,
        limits=LIMITS + ((' ' + HOST_LIMITS) if host_report else ''),
        **({'impact_history': history} if history else {}),
        **({'host': host_report} if host_report else {}),
        **system_sky,
        **({'disc': dict(_disc_reading(disc, cfg, lat, lon),
                         # This moment on the prime meridian's clock, so the
                         # disc's own map draws its night for the very moment
                         # (world/frame_weather.py night_png day, prime_hour).
                         prime_hour=prime_hour,
                         region=disc.get('region'))}
           if disc is not None else {}))


def _disc_reading(disc, cfg, lat, lon):
    """What the explorer says on a disc world: the disc's size on its
    picture, where the observer stands on it, and where its sun goes. Under
    a sun standing over the hub it is always day: the sun stands overhead
    at the hub and lower toward the rim, as high there as ``rim_altitude``."""
    from .disc_shape import climate_lat_deg
    from .disc_worlds import FRAME_PAST_RIM, hub_of
    rim_lat = 90.0 - float(disc["rim_deg"])
    out = {"sun": disc.get("sun"), "rim_km": float(disc["rim_km"]),
           "half_km": round(float(disc["rim_km"]) * FRAME_PAST_RIM, 3),
           "globe_radius_km": float(disc["globe_radius_km"]),
           "observer": hub_of(disc, lat, lon)}
    if disc.get("sun") == "hub":
        out["rim_altitude_deg"] = round(float(climate_lat_deg(rim_lat, cfg)), 1)
    return out
