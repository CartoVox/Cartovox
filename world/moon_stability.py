"""Whether a planet's moons keep their orbits: a short N-body run.

The sky screens each moon against the Roche limit, the Hill sphere and its
neighbours' mutual Hill radii (world/sky_observatory.py ``screen``). Those are
rules of thumb for one moon at a time. Several moons pull on one another and
on the planet, and the star pulls the outer ones away (the Hill problem), so
a set every screen passes can still throw a moon out within a few orbits.

This runs the planet's moons for ``RUN_ORBITS`` orbits of the outermost, in a
planet-centred frame:

* the planet's gravity on each moon, G (M + m) / r^2;
* each other moon's pull, with the indirect term for the planet the frame
  rides on;
* the star's tide, G M_star / a^3 (3 (r . s) s - r), with s the star's
  direction turning once a year (Hill's approximation, valid well inside the
  Hill sphere and growing toward it).

Orbits start circular at each moon's distance, inclination, node and phase,
tilted with the planet's equator against its orbit. Integration is
kick-drift-kick leapfrog, symplectic, ``STEPS_PER_INNER_ORBIT`` steps to the
innermost orbit and at most ``MAX_STEPS`` steps in all; a run cut short says
so. A moon is lost when it falls inside the planet or within its Roche limit,
strays past half the Hill radius, meets another moon, or its distance from
the planet leaves ``DRIFT_SHARE`` of where it began (orbits that do that
cross or are about to). Passing is not a proof of stability over the age of
the system, only that the set does not come apart in the time run.
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Dict, Mapping, Sequence, Tuple

import numpy as np

#: G times one Earth mass, km3/s2; one solar mass, km3/s2.
GM_EARTH_KM3_S2 = 398600.4418
GM_SUN_KM3_S2 = 1.32712440018e11
LUNAR_MASS_EARTH = 0.0123000371
AU_KM = 149597870.7
#: Orbits of the outermost moon run, steps per innermost orbit, and the most
#: steps in all (the check stays well under a second).
RUN_ORBITS = 100
STEPS_PER_INNER_ORBIT = 120
MAX_STEPS = 24000
#: A moon whose distance from the planet leaves this share of its start has
#: lost its orbit.
DRIFT_SHARE = 0.3
#: Past this share of the Hill radius the star takes a moon.
ESCAPE_HILL_SHARE = 0.5


def _orbit_basis(inclination_deg: float, node_deg: float, tilt_deg: float) -> np.ndarray:
    """Rows: the orbit plane's x and y axes in the planet's orbital frame."""
    def rx(angle):
        c, s = math.cos(angle), math.sin(angle)
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])

    def rz(angle):
        c, s = math.cos(angle), math.sin(angle)
        return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    turn = rx(math.radians(tilt_deg)) @ rz(math.radians(node_deg)) @ rx(math.radians(inclination_deg))
    return turn[:, :2].T


def run(moons: Sequence[Mapping[str, Any]], *, planet_mass_earth: float, planet_radius_km: float,
        star_mass_solar: float, orbit_au: float, year_days: float, tilt_deg: float,
        hill_km: float) -> Dict[str, Any]:
    """The N-body verdict on a set of moons: whether every one keeps its orbit
    over the run, how long that was, and what came apart."""
    moons = [m for m in moons if float(m.get("mass_lunar", 0.0)) > 0.0]
    if not moons:
        return {"stable": True, "simulated_days": 0.0, "outer_orbits": 0.0, "events": [],
                "complete": True}
    return dict(_run(tuple((str(m["name"]), float(m["mass_lunar"]), float(m["distance_km"]),
                            float(m.get("radius_km", 1737.4)), float(m.get("inclination_deg", 0.0)),
                            float(m.get("node_deg", 0.0)), float(m.get("phase_deg", 0.0)))
                           for m in moons),
                     float(planet_mass_earth), float(planet_radius_km), float(star_mass_solar),
                     float(orbit_au), float(year_days), float(tilt_deg), float(hill_km)))


@lru_cache(maxsize=64)
def _run(moons: Tuple[Tuple[Any, ...], ...], planet_mass_earth, planet_radius_km, star_mass_solar,
         orbit_au, year_days, tilt_deg, hill_km) -> Dict[str, Any]:
    names = [m[0] for m in moons]
    gm_planet = GM_EARTH_KM3_S2 * planet_mass_earth
    gm = np.array([GM_EARTH_KM3_S2 * LUNAR_MASS_EARTH * m[1] for m in moons])
    start = np.array([m[2] for m in moons])
    radius = np.array([m[3] for m in moons])
    position = np.zeros((len(moons), 3))
    velocity = np.zeros((len(moons), 3))
    for i, (_name, _mass, distance, _radius, inclination, node, phase) in enumerate(moons):
        basis = _orbit_basis(inclination, node, tilt_deg)
        angle = math.radians(phase)
        speed = math.sqrt((gm_planet + gm[i]) / distance)
        position[i] = distance * (math.cos(angle) * basis[0] + math.sin(angle) * basis[1])
        velocity[i] = speed * (-math.sin(angle) * basis[0] + math.cos(angle) * basis[1])
    periods = 2 * math.pi * np.sqrt(start ** 3 / (gm_planet + gm))
    dt = float(periods.min()) / STEPS_PER_INNER_ORBIT
    wanted = RUN_ORBITS * float(periods.max())
    steps = int(min(MAX_STEPS, math.ceil(wanted / dt)))
    tide = GM_SUN_KM3_S2 * star_mass_solar / (orbit_au * AU_KM) ** 3
    year_s = max(year_days, 1e-6) * 86400.0
    # Each moon's Roche limit (fluid), where the planet would pull it apart.
    density_ratio = planet_mass_earth / np.maximum(gm / GM_EARTH_KM3_S2, 1e-30)
    roche = 2.44 * radius * density_ratio ** (1 / 3)
    floor = np.maximum(roche, planet_radius_km + radius)

    def acceleration(r, t):
        distance = np.linalg.norm(r, axis=1)
        a = -(gm_planet + gm)[:, None] * r / distance[:, None] ** 3
        between = r[None, :, :] - r[:, None, :]                        # j - i
        apart = np.linalg.norm(between, axis=2)
        np.fill_diagonal(apart, np.inf)
        a += (gm[None, :, None] * between / apart[:, :, None] ** 3).sum(axis=1)
        a -= (gm[:, None] * r / distance[:, None] ** 3).sum(axis=0)[None, :]
        a += gm[:, None] * r / distance[:, None] ** 3                   # not the moon on itself
        angle = 2 * math.pi * t / year_s
        sun = np.array([math.cos(angle), math.sin(angle), 0.0])
        a += tide * (3 * (r @ sun)[:, None] * sun[None, :] - r)
        return a, distance, apart

    events = []
    t = 0.0
    a, distance, apart = acceleration(position, t)
    for _step in range(steps):
        velocity += 0.5 * dt * a
        position += dt * velocity
        t += dt
        a, distance, apart = acceleration(position, t)
        velocity += 0.5 * dt * a
        lost = []
        for i, name in enumerate(names):
            if distance[i] <= floor[i]:
                lost.append(f"{name} falls inside the planet's Roche limit")
            elif hill_km > 0 and distance[i] >= ESCAPE_HILL_SHARE * hill_km:
                lost.append(f"{name} is pulled away by the star")
            elif abs(distance[i] - start[i]) > DRIFT_SHARE * start[i]:
                lost.append(f"{name} loses its orbit")
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                if apart[i, j] <= radius[i] + radius[j]:
                    lost.append(f"{names[i]} and {names[j]} collide")
        if lost:
            events = lost
            break
    days = t / 86400.0
    return {"stable": not events, "simulated_days": round(days, 1),
            "outer_orbits": round(t / float(periods.max()), 1), "events": events,
            "complete": bool(events) or steps * dt >= wanted * (1 - 1e-9)}
