"""What a desert is made of, and how hot its ground gets by day and by night.

A tester, of two deserts in their world:

    "one of my deserts is made of white sand, and the other is black volcanic
    sand ... white sand deserts are very interesting. the sand actually
    doesnt get hot ... Volcanic sand desert will be much hotter of course"

They are right about the physics, and it is almost all one number: how much
of the sunlight the ground throws back (its albedo). Fresh gypsum dunes at
White Sands reflect about 60% of it, ordinary quartz sand seas 35-45%,
Iceland's basaltic sandplains about 11%. Whatever is not reflected heats the
ground, so at midday a black sand desert is tens of degrees hotter underfoot
than a white one under the same sun and the same air.

CartoVox's climate solves four seasons, not days and nights, and it has no
surface energy budget: its temperatures are near-surface *air* on a
calibrated profile. So this module does not pretend the climate model knows
about sand. It adds two honest things on top of it:

* **Ground temperature by day and by night** (`ground_day_night`), derived
  from the solved seasonal air temperature, the world's own star and tilt,
  the latitude, height, pressure, gravity and how dry the country is. It is a
  one-dimensional surface energy balance over a conducting soil column,
  stepped through a day until it repeats: sunlight absorbed according to the
  ground's albedo, longwave radiation out and back from the sky, heat carried
  into the air (strongly by day, weakly on a still night), a little
  evaporation where the ground is moist, and heat stored in the ground
  according to its thermal inertia. Nothing about it is written into the
  world; the cell inspector, the dossiers and the travel planner compute it
  when asked.

* **A small, local change to the air over a sand of unusual colour**
  (`apply_air_temperature`), calibrated on the one mesoscale measurement
  there is: over White Sands (albedo 0.60 against 0.20-0.25 around it) the
  daytime air was on average 1-2 °C cooler than its surroundings. That is a
  daily-mean shift of well under a degree for ordinary sunshine, applied only
  inside the drawn region and only on its open, dry ground.

The evidence packet (albedo sources, the model, before/after numbers) is
docs/scientific-evidence/desert-sand-2026-09-28/.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

STEFAN_BOLTZMANN = 5.670374419e-8
#: Volumetric heat capacity of dry-to-damp sand, J m-3 K-1 (Oke, Boundary
#: Layer Climates, table 2.1: dry sandy soil 1.28e6). Thermal inertia is what
#: differs between the grounds below; conductivity follows from it.
HEAT_CAPACITY = 1.3e6
#: Heat carried from the ground into the air, W m-2 K-1: a convecting
#: afternoon over hot ground, and the still, stable air of a clear desert
#: night, when the ground cools by radiation largely on its own.
TRANSFER_DAY = 15.0
TRANSFER_NIGHT = 4.0
#: Minimum warm-up cycles; publication also requires cyclic temperatures and
#: mean surface heat input to close within the explicit tolerances below.
SPIN_UP_DAYS = 3  # minimum; output is read only after the repeating cycle closes
MAX_SPIN_UP_DAYS = 60
CYCLE_TOLERANCE_C = .05
ENERGY_TOLERANCE_WM2 = .1
#: Largest step, as a fraction of the skin layer's own relaxation time
#: (conduction plus exchange with air and sky), the explicit step may take.
#: Forward stepping diverges at 2; 1.8 keeps a margin, including dense air and
#: slow rotation where surface exchange can set the stricter step.
STEP_EXCHANGE_LIMIT = 1.8
REFERENCE_GRAVITY_MS2 = 9.80665
DRY_AIR_GAS_CONSTANT = 287.0  # J kg-1 K-1; composition is an explicit approximation.


def ground_atmosphere(air_mean_c, elevation_m, dryness, surface_pressure_bar=1.0,
                      gravity_ms2=REFERENCE_GRAVITY_MS2):
    """Compact dry-air/grey-column response, not a radiative-transfer solver.

    FAO clear-sky transmission is bounded before optical-depth scaling. A
    hydrostatic isothermal column gives local pressure; bulk heat exchange
    scales with density relative to one bar at the same air temperature.
    The dry/cloudy sky's reference emissivity scales with overlying mass.
    Greenhouse temperature forcing is already in the solved air, not added here.
    """
    air, height, dry, pressure, gravity = np.broadcast_arrays(
        np.asarray(air_mean_c, float) + 273.15, np.asarray(elevation_m, float),
        np.asarray(dryness, float), np.asarray(surface_pressure_bar, float),
        np.asarray(gravity_ms2, float))
    if (not all(np.isfinite(value).all() for value in (air, height, dry, pressure, gravity))
            or np.any(air <= 0) or np.any(pressure < 0) or np.any(gravity <= 0)):
        raise ValueError('Ground atmosphere needs finite inputs, positive temperature/gravity and nonnegative pressure')
    height = np.maximum(height, 0.)
    dry = np.clip(dry, 0., 1.)
    cloud = .05 + .45 * (1. - dry)
    clear = np.clip(.75 + 2e-5 * height, 0., 1.)
    reference_transmit = clear * (1. - .65 * cloud)
    # FAO's linear relation is qualified only below 6 km. Continue from that
    # boundary with diminishing hydrostatic optical depth, approaching one
    # above the atmosphere instead of extrapolating beyond available sunlight.
    upper_mass = np.exp(-REFERENCE_GRAVITY_MS2 * np.maximum(height - 6000., 0.)
                        / (DRY_AIR_GAS_CONSTANT * air))
    reference_transmit = np.where(height <= 6000., reference_transmit,
        np.exp(np.log(.87 * (1. - .65 * cloud)) * upper_mass))
    # The reference transmission already contains the altitude correction;
    # scale only the sea-level column ratio here to avoid counting height twice.
    column_ratio = pressure * REFERENCE_GRAVITY_MS2 / gravity
    transmit = reference_transmit ** column_ratio
    local_pressure = pressure * np.exp(-gravity * height / (DRY_AIR_GAS_CONSTANT * air))
    local_column_ratio = local_pressure * REFERENCE_GRAVITY_MS2 / gravity
    reference_sky = .70 + .12 * (1. - dry) + .2 * cloud
    sky = -np.expm1(np.log1p(-reference_sky) * local_column_ratio)
    return {'local_pressure_bar': local_pressure,
            'shortwave_transmissivity': transmit, 'sky_emissivity': sky,
            'transfer_day_wm2k': TRANSFER_DAY * local_pressure,
            'transfer_night_wm2k': TRANSFER_NIGHT * local_pressure}


@dataclass(frozen=True)
class GroundMaterial:
    key: str
    label: str
    #: Broadband shortwave albedo.
    albedo: float
    #: Broadband thermal emissivity.
    emissivity: float
    #: Thermal inertia, J m-2 K-1 s-1/2 (dry sand ~600-900, damp sand or rock
    #: ~1,500-2,500; Oke table 2.1, Scheidt et al. 2010 for White Sands).
    inertia: float
    #: Share of the absorbed sunlight spent evaporating water rather than
    #: heating the ground: gypsum dunes stay damp just under the surface over
    #: a shallow water table; dry sand hardly at all.
    evaporation: float
    #: Colour on the map (relief, biomes, illustrated art).
    colour: Tuple[int, int, int]
    #: One plain sentence for the described region's reply.
    says: str


#: The grounds an author can name. Albedo values and their sources are in the
#: evidence packet; the ordinary golden sand is what "sand" means unqualified.
MATERIALS: Tuple[GroundMaterial, ...] = (
    GroundMaterial(
        "gypsum", "White gypsum sand", 0.55, 0.95, 1100.0, 0.20, (240, 237, 228),
        "white gypsum sand, which throws back over half the sunlight and "
        "keeps a little damp just under the surface, so even at midday the "
        "ground stays close to the air's own temperature, where ordinary "
        "sand runs far hotter than the air"),
    GroundMaterial(
        "quartz", "Pale quartz sand", 0.45, 0.90, 800.0, 0.02, (236, 226, 200),
        "pale quartz sand, which throws back nearly half the sunlight, so "
        "the ground runs cooler than ordinary desert sand"),
    GroundMaterial(
        "golden", "Golden sand", 0.37, 0.92, 800.0, 0.02, (222, 192, 130),
        "golden sand, the ordinary sand of a desert"),
    GroundMaterial(
        "red", "Red iron-stained sand", 0.27, 0.93, 800.0, 0.02, (194, 110, 66),
        "red, iron-stained sand, which soaks up more sun than golden sand "
        "and runs hotter at midday"),
    GroundMaterial(
        "basalt", "Black volcanic sand", 0.11, 0.95, 900.0, 0.02, (58, 55, 56),
        "black volcanic sand, which soaks up nearly all the sunlight, so the "
        "ground at midday is the hottest of any desert and punishing to walk "
        "on; its nights are as cold as any desert's, so the swing between "
        "day and night is the largest"),
    GroundMaterial(
        "salt", "Salt flat", 0.55, 0.93, 1500.0, 0.05, (241, 240, 234),
        "a salt flat, a hard white crust that throws back over half the "
        "sunlight and stays far cooler than sand around it"),
    GroundMaterial(
        "stony", "Stony desert", 0.22, 0.94, 1600.0, 0.02, (140, 114, 90),
        "stony desert (reg or hamada), a pavement of dark, wind-polished "
        "stone that heats more than sand by day and holds some of it into "
        "the night"),
)
MATERIAL_INDEX = {material.key: index + 1 for index, material in enumerate(MATERIALS)}
BY_KEY = {material.key: material for material in MATERIALS}

#: Open desert ground as the climate model already imagines it: Earth's arid
#: lands average about 0.3 (between rock and lithosols near 0.2 and the
#: brightest sand sheets near 0.5, Tsvetsinskaya et al. 2002). The air
#: temperature is shifted only by the difference from this, so ground nobody
#: described keeps the model's air exactly.
REFERENCE = GroundMaterial(
    "desert", "Desert ground", 0.30, 0.93, 900.0, 0.03, (0, 0, 0),
    "desert ground of sand and gravel")

#: The ground that shows a sand's colour and follows its heat: open, dry
#: country. A sand written over a forest stays a forest.
OPEN_DRY_BIOMES = ("hot_desert", "cold_desert", "polar_desert", "salt_pan",
                   "semi_arid", "cold_steppe", "sand_dunes")


def material(key_or_id: Any) -> Optional[GroundMaterial]:
    """A material by key or saved id (0 and unknown are None)."""
    if isinstance(key_or_id, str):
        return BY_KEY.get(key_or_id)
    try:
        index = int(key_or_id)
    except (TypeError, ValueError):
        return None
    return MATERIALS[index - 1] if 1 <= index <= len(MATERIALS) else None


# ---------------------------------------------------------------------------
# Ground temperature through a day
# ---------------------------------------------------------------------------

def dryness_from_aridity(aridity: Any) -> np.ndarray:
    """1 in a true desert (rain under a quarter of the Köppen threshold), 0 where
    it is not dry at all."""
    value = np.asarray(aridity, dtype=float)
    return np.clip((1.0 - value) / 0.75, 0.0, 1.0)


class GroundCycleConvergenceError(ValueError):
    """Valid inputs did not yield an accepted repeating temperature cycle."""


def ground_day_night(materials: Sequence[GroundMaterial], latitude_deg: Any,
                     air_mean_c: Any, *, declination_deg: Any,
                     stellar_flux_wm2: Any = 1361.0, elevation_m: Any = 0.0,
                     dryness: Any = 1.0, day_hours: float = 24.0,
                     surface_pressure_bar: Any = 1.0,
                     gravity_ms2: Any = REFERENCE_GRAVITY_MS2) -> Dict[str, np.ndarray]:
    """Ground (skin) temperature through one repeating day, per point.

    Every argument but the scalars is broadcast over the points. ``air_mean_c``
    is the season's mean near-surface air temperature, as the climate solved
    it; the air is given the daily swing a dry or humid climate has (about
    18 °C in a true desert, about 9 °C in wet country), peaking mid-afternoon.
    Stellar flux may be one scalar or one value per point/day.

    Returns the day's maximum, minimum and mean ground temperature (°C), the
    air's own maximum and minimum, and the ground's peak in elapsed hours of
    this planet's day (not a normalized 24-hour clock).
    """
    found = ground_day_nights([_cycle(
        materials, latitude_deg, air_mean_c, declination_deg=declination_deg,
        stellar_flux_wm2=stellar_flux_wm2, elevation_m=elevation_m, dryness=dryness,
        day_hours=day_hours, surface_pressure_bar=surface_pressure_bar,
        gravity_ms2=gravity_ms2)])[0]
    if isinstance(found, Exception):
        raise found
    return found


def _cycle(materials: Sequence[GroundMaterial], latitude_deg: Any, air_mean_c: Any, *,
           declination_deg: Any, stellar_flux_wm2: Any, elevation_m: Any, dryness: Any,
           day_hours: float, surface_pressure_bar: Any, gravity_ms2: Any) -> Dict[str, Any]:
    """One reading's column, its time step and its day, ready to step.

    Everything here is the reading's own: its stable step is the strictest
    of its own points, so a reading steps exactly as it would alone, however
    many are stepped beside it (:func:`ground_day_nights`).
    """
    count = len(materials)
    shape = (count,)

    def points(value):
        return np.broadcast_to(np.asarray(value, dtype=float), shape).copy()

    albedo = np.array([m.albedo for m in materials], dtype=float)
    emissivity = np.array([m.emissivity for m in materials], dtype=float)
    inertia = np.array([m.inertia for m in materials], dtype=float)
    evaporation = np.array([m.evaporation for m in materials], dtype=float)
    lat = np.radians(points(latitude_deg))
    decl = np.radians(points(declination_deg))
    air_mean = points(air_mean_c) + 273.15
    stellar_flux = points(stellar_flux_wm2)
    height = np.maximum(points(elevation_m), 0.0)
    dry = np.clip(points(dryness), 0.0, 1.0)
    day_s = max(1.0, float(day_hours)) * 3600.0

    atmosphere = ground_atmosphere(points(air_mean_c), height, dry,
                                    points(surface_pressure_bar), points(gravity_ms2))
    transmit = atmosphere['shortwave_transmissivity']
    sky = atmosphere['sky_emissivity']
    transfer_day = atmosphere['transfer_day_wm2k']
    transfer_night = atmosphere['transfer_night_wm2k']
    air_swing = 9.0 + 9.0 * dry

    conductivity = inertia ** 2 / HEAT_CAPACITY
    diffusivity = conductivity / HEAT_CAPACITY
    omega = 2.0 * math.pi / day_s
    damping = np.sqrt(2.0 * diffusivity / omega)
    # Layers in units of each ground's own damping depth, so one time step
    # is stable for all of them; the column reaches five damping depths.
    layers = 24
    depth = np.concatenate([[0.0], np.cumsum(0.12 * 1.05 ** np.arange(layers - 1))])
    depth *= 5.0 / depth[-1]
    z = depth[None, :] * damping[:, None]
    dz = np.diff(z, axis=1)
    limit = float(0.4 * np.min(dz[:, 0] ** 2 / diffusivity))
    # The skin layer also trades heat with the air and the sky. Its half
    # layer thickens only with the square root of the day, so on a long day
    # that exchange, not conduction, sets the stable step (a month-long day
    # otherwise runs away to hundreds of degrees below zero). The exchange is
    # bounded by the hottest the skin can get, radiative balance under the
    # noon sun, and the step is held to STEP_EXCHANGE_LIMIT of its rate.
    noon = np.clip(np.cos(lat - decl), 0.0, None)
    noon_absorbed = ((1.0 - albedo) * (1.0 - evaporation) * stellar_flux
                     * transmit * noon)
    air_hot = air_mean + air_swing / 2.0
    hottest = np.maximum((noon_absorbed / (emissivity * STEFAN_BOLTZMANN)
                          + sky * air_hot ** 4) ** 0.25, air_hot)
    exchange = np.maximum(transfer_day, transfer_night) + 4.0 * emissivity * STEFAN_BOLTZMANN * hottest ** 3
    skin_rate = (conductivity / dz[:, 0] + exchange) / (HEAT_CAPACITY * dz[:, 0] / 2.0)
    limit = min(limit, float(STEP_EXCHANGE_LIMIT / np.max(skin_rate)))
    steps = int(math.ceil(day_s / limit))
    dt = day_s / steps
    capacity = np.empty((count, layers))
    capacity[:, 0] = HEAT_CAPACITY * dz[:, 0] / 2.0
    capacity[:, 1:-1] = HEAT_CAPACITY * (dz[:, :-1] + dz[:, 1:]) / 2.0
    capacity[:, -1] = HEAT_CAPACITY * dz[:, -1] / 2.0

    hours = (np.arange(steps) + 0.5) * dt / day_s * 24.0  # normalized phase clock
    hour_angle = 2.0 * math.pi * (hours / 24.0 - 0.5)
    sun = np.clip(np.sin(lat)[:, None] * np.sin(decl)[:, None]
                  + (np.cos(lat) * np.cos(decl))[:, None] * np.cos(hour_angle)[None, :],
                  0.0, None)
    absorbed = ((1.0 - albedo) * (1.0 - evaporation) * stellar_flux
                * transmit)[:, None] * sun
    air = air_mean[:, None] + (air_swing / 2.0)[:, None] * np.cos(
        2.0 * math.pi * (hours - 15.0) / 24.0)[None, :]
    back = (emissivity * sky)[:, None] * STEFAN_BOLTZMANN * air ** 4

    # Seed the mean with the mean radiative/bulk balance, rather than air+5 K.
    # The latter leaves a large arbitrary store of heat in a thin-air column.
    mean_input = absorbed.mean(axis=1) + back.mean(axis=1)
    mean_transfer = (transfer_day + transfer_night) / 2.
    lo, hi = np.zeros(count), hottest.copy()
    for _ in range(48):
        mid = (lo + hi) / 2.
        balance = mean_input - emissivity * STEFAN_BOLTZMANN * mid**4 - mean_transfer * (mid - air_mean)
        lo = np.where(balance > 0, mid, lo)
        hi = np.where(balance > 0, hi, mid)
    column = np.repeat(((lo + hi) / 2.)[:, None], layers, axis=1)
    return {
        "count": count, "layers": layers, "steps": steps, "dt": dt, "day_s": day_s,
        "hours": hours, "air": air, "atmosphere": atmosphere, "column": column,
        "incoming": absorbed + back, "emissivity": emissivity,
        "transfer_day": transfer_day, "transfer_night": transfer_night,
        "conductivity": conductivity, "dz": dz, "capacity": capacity,
        "mean_transfer": mean_transfer,
    }


def ground_day_nights(cycles: Sequence[Mapping[str, Any]]) -> List[Any]:
    """Step many readings' columns together, each to its own repeating day.

    Readings that share a time step and a day are stepped side by side in one
    set of arrays; each leaves the set on the day its own cycle closes, so it
    takes the same steps, the same warm-up days and the same shifts it would
    alone, and every number in its result is bit-for-bit the same (a book of
    dossiers reads hundreds of cells; numpy's per-call cost, not the
    arithmetic, was the time). Returns each reading's result, or the
    GroundCycleConvergenceError it raised, in order.
    """
    out: List[Any] = [None] * len(cycles)
    groups: Dict[Tuple[int, float, float], List[int]] = {}
    for index, cycle in enumerate(cycles):
        groups.setdefault((cycle["steps"], cycle["dt"], cycle["day_s"]), []).append(index)
    for members in groups.values():
        for index, result in zip(members, _step_together([cycles[i] for i in members])):
            out[index] = result
    return out


def _step_together(cycles: Sequence[Mapping[str, Any]]) -> List[Any]:
    """Readings with one time step and one day, stepped in one set of arrays."""
    first = cycles[0]
    layers, steps, dt, day_s = first["layers"], first["steps"], first["dt"], first["day_s"]
    hours = first["hours"]
    sizes = [cycle["count"] for cycle in cycles]

    def joined(key):
        return np.concatenate([cycle[key] for cycle in cycles], axis=0)

    column = joined("column")
    incoming_all = joined("incoming")
    air_all = joined("air")
    emissivity_all = joined("emissivity")
    transfer_day_all = joined("transfer_day")
    transfer_night_all = joined("transfer_night")
    conductivity_all = joined("conductivity")
    dz_all = joined("dz")
    capacity_all = joined("capacity")
    mean_transfer_all = joined("mean_transfer")
    results: List[Any] = [None] * len(cycles)
    # The readings still stepping, and the rows of the arrays they own.
    active = list(range(len(cycles)))
    rows = np.arange(sum(sizes))

    def pick(values):
        return values[rows]

    count = int(rows.size)
    emissivity, transfer_day, transfer_night = (
        pick(emissivity_all), pick(transfer_day_all), pick(transfer_night_all))
    conductivity, dz, capacity = pick(conductivity_all), pick(dz_all), pick(capacity_all)
    mean_transfer = pick(mean_transfer_all)
    air = pick(air_all)
    surface = np.empty((count, steps))
    # The time step below runs thousands of times on a handful of points, so
    # its cost is numpy's per-call overhead, not arithmetic. Written plainly
    # it is
    #   net = absorbed + back - emissivity·σ·top⁴ - transfer·(top - air)
    #   flux = conductivity · diff(column) / dz
    #   gain = [net + flux₀, diff(flux), -flux_last]   (insulated base)
    #   column += dt · gain / capacity
    # Here the column is updated in place through views made once, and the
    # skin's net gain is kept negated as the first of a padded row of fluxes
    # (one subtraction then makes every layer's gain). Negation and swapping
    # a sum's or a product's terms are exact in floating point, so every
    # reading is bit-for-bit the plain form's (a book of dossiers asks for
    # hundreds of cells; the plain form was most of a Foundry export).
    def views():
        incoming = pick(incoming_all).T.copy()
        air_by_step = air.T.copy()
        radiating = emissivity * STEFAN_BOLTZMANN
        conduct = conductivity[:, None]
        top, upper, lower = column[:, 0], column[:, :-1], column[:, 1:]
        # [-net, flux between layers..., 0 at the insulated base]
        padded = np.zeros((count, layers + 1))
        loss, flux = padded[:, 0], padded[:, 1:-1]
        gain = np.empty_like(column)
        padded_upper, padded_lower = padded[:, :-1], padded[:, 1:]
        return (incoming, air_by_step, radiating, conduct, top, upper, lower,
                loss, flux, gain, padded_upper, padded_lower)

    (incoming, air_by_step, radiating, conduct, top, upper, lower,
     loss, flux, gain, padded_upper, padded_lower) = views()
    for day in range(MAX_SPIN_UP_DAYS):
        start_column = column.copy()
        net_sum = np.zeros(count)
        for step in range(steps):
            above = top - air_by_step[step]
            transfer = np.where(above > 0., transfer_day, transfer_night)
            np.subtract(radiating * top ** 4, incoming[step], out=loss)
            loss += transfer * above
            np.subtract(lower, upper, out=flux)
            flux *= conduct
            flux /= dz
            np.subtract(padded_lower, padded_upper, out=gain)
            gain *= dt
            gain /= capacity
            column += gain
            surface[:, step] = top
            net_sum -= loss
        residual = net_sum / steps
        change = np.max(np.abs(column - start_column), axis=1)
        storage = np.sum(capacity * (column - start_column), axis=1)
        accounting_error = storage / day_s - residual
        # Each reading closes on its own points alone, as it would stepped
        # by itself, and leaves the set with this day's cycle.
        offset, still, kept = 0, [], []
        for reading in active:
            size = sizes[reading]
            own = slice(offset, offset + size)
            offset += size
            if (day + 1 >= SPIN_UP_DAYS and np.all(change[own] <= CYCLE_TOLERANCE_C)
                    and np.all(np.abs(residual[own]) <= ENERGY_TOLERANCE_WM2)):
                results[reading] = _cycle_result(
                    cycles[reading], surface[own], change[own], residual[own],
                    accounting_error[own], day + 1)
            else:
                still.append(reading)
                kept.append(np.arange(own.start, own.stop))
        if not still:
            active = still
            break
        if day + 1 < MAX_SPIN_UP_DAYS:
            # A uniform mean shift accelerates only discarded warm-up cycles.
            # The reported cycle is unmodified and conserves column energy.
            sensitivity = mean_transfer + 4 * emissivity * STEFAN_BOLTZMANN * surface.mean(axis=1)**3
            shift = residual / sensitivity
            column += np.maximum(shift, 1. - column.min(axis=1))[:, None]
        if len(still) < len(active):
            local = np.concatenate(kept)
            column = column[local]
            rows = rows[local]
            count = int(rows.size)
            emissivity, transfer_day, transfer_night = (
                pick(emissivity_all), pick(transfer_day_all), pick(transfer_night_all))
            conductivity, dz, capacity = pick(conductivity_all), pick(dz_all), pick(capacity_all)
            mean_transfer = pick(mean_transfer_all)
            air = pick(air_all)
            surface = np.empty((count, steps))
            (incoming, air_by_step, radiating, conduct, top, upper, lower,
             loss, flux, gain, padded_upper, padded_lower) = views()
        active = still
    for reading in active:
        results[reading] = GroundCycleConvergenceError(
            'Ground cycle did not converge; no periodic ground reading is available')
    return results


def _cycle_result(cycle: Mapping[str, Any], surface: np.ndarray, change: np.ndarray,
                  residual: np.ndarray, accounting_error: np.ndarray, days: int) -> Dict[str, Any]:
    air, hours, day_s = cycle["air"], cycle["hours"], cycle["day_s"]
    peak = surface.argmax(axis=1)
    return {
        "max_c": surface.max(axis=1) - 273.15,
        "min_c": surface.min(axis=1) - 273.15,
        "mean_c": surface.mean(axis=1) - 273.15,
        "air_max_c": air.max(axis=1) - 273.15,
        "air_min_c": air.min(axis=1) - 273.15,
        "peak_hour": hours[peak] * (day_s / (24.0 * 3600.0)),
        **cycle["atmosphere"],
        'spinup_days': np.full(cycle["count"], days),
        'cycle_change_c': change,
        'energy_residual_wm2': residual,
        'energy_accounting_error_wm2': accounting_error,
    }


def season_declinations(latitude_deg: float, obliquity_deg: float) -> Tuple[float, float]:
    """The sun's declination at this place's midsummer and midwinter.

    The sun climbs no higher than the tilt the seasons see: a planet tilted
    97 degrees is one of 83 turned over (orbit.effective_obliquity).
    """
    from .orbit import effective_obliquity
    tilt = effective_obliquity(abs(float(obliquity_deg)))
    north = float(latitude_deg) >= 0.0
    return (tilt, -tilt) if north else (-tilt, tilt)


#: A hot desert summer the reading quotes when no world is at hand: a
#: subtropical desert at 25°, 33 °C mean summer air, 300 m up, Earth's sun.
EXAMPLE_SUMMER = {"latitude_deg": 25.0, "air_mean_c": 33.0, "elevation_m": 300.0,
                  "declination_deg": 23.44, "dryness": 1.0}


def example_midday(key: str) -> Tuple[float, float]:
    """(this ground, ordinary desert ground) at midday in a hot desert summer."""
    found = BY_KEY[key]
    result = ground_day_night([found, REFERENCE], EXAMPLE_SUMMER["latitude_deg"],
                              EXAMPLE_SUMMER["air_mean_c"],
                              declination_deg=EXAMPLE_SUMMER["declination_deg"],
                              elevation_m=EXAMPLE_SUMMER["elevation_m"],
                              dryness=EXAMPLE_SUMMER["dryness"])
    return float(result["max_c"][0]), float(result["max_c"][1])


_EXAMPLES: Dict[str, Tuple[float, float]] = {}


def reading_example(key: str) -> str:
    """Quote computed example temperatures, distinguished from a saved world."""
    if key not in _EXAMPLES:
        _EXAMPLES[key] = example_midday(key)
    here, ordinary = _EXAMPLES[key]
    if abs(here - ordinary) < 1.5:
        return f"at midday in a hot desert summer, about {_about(here)} °C"
    return (f"at midday in a hot desert summer, about {_about(here)} °C "
            f"where ordinary desert ground is about {_about(ordinary)} °C")


def _about(value: float) -> int:
    """Ground temperatures are estimates; say them in whole degrees."""
    return int(round(value))


# ---------------------------------------------------------------------------
# Where the author put each sand
# ---------------------------------------------------------------------------

def surface_regions(grid, described: Iterable[Mapping[str, Any]]) -> List[Tuple[np.ndarray, str]]:
    """(mask, material key) for every enabled drawn region that names a ground."""
    from .region_briefs import region_mask, ground_regions
    return [(region_mask(grid, region), key) for region, key in ground_regions(described)]


def _edge_weight(grid, mask: np.ndarray) -> np.ndarray:
    """1 well inside a drawn shape, easing to 0 across its outer few cells."""
    from .sphere import jump_flood_distance
    inside_km, _ = jump_flood_distance(grid, ~mask)
    cell_km = math.pi * float(grid.radius_km) / max(grid.h, 1)
    return np.where(mask, np.clip(inside_km / (3.0 * cell_km), 0.0, 1.0), 0.0)


def _provisional_dryness(cfg, climate, land: np.ndarray) -> np.ndarray:
    """How open and dry the ground will be, before the biomes are drawn: the
    same Köppen dryness test `biomes.classify` applies."""
    from .biomes import dry_line
    aridity = climate.precip_annual / np.maximum(dry_line(cfg, climate), 1e-6)
    # All of a desert (aridity < 0.5), fading out across the steppe.
    return np.where(land, np.clip((1.0 - aridity) / 0.5, 0.0, 1.0), 0.0)


#: The White Sands calibration (Fishman, Taha & Akbari, LBL 1994): over a
#: gypsum dune field of about 35 x 40 km, albedo 0.60 against 0.20-0.25 around
#: it, the daytime air averaged 1-2 °C cooler in June and August. Written as
#: the daily-mean air change per unit change in the share of sunlight that
#: heats the ground, at White Sands' own June sunshine: 1.5 °C by day over a
#: share difference of 0.40, times the 0.59 of a June day the sun is up there.
AIR_CHANGE_PER_HEATING_SHARE_C = 1.5 / 0.397 * 0.59
#: White Sands (32.9° N) at the June solstice, Earth's sun, top of atmosphere.
WHITE_SANDS_LATITUDE_DEG = 32.9
EARTH_SOLAR_CONSTANT = 1361.0
#: Never more than this, however bright or dark: the calibration is one
#: dune field, and nothing measured says a larger one cools further.
AIR_CHANGE_LIMIT_C = 1.5


def _reference_sunshine() -> float:
    from .orbit import daily_mean_insolation
    return float(daily_mean_insolation(
        np.radians(WHITE_SANDS_LATITUDE_DEG), np.radians(23.44),
        EARTH_SOLAR_CONSTANT))


def heating_share(found: GroundMaterial) -> float:
    """The share of the sunlight reaching the ground that goes into heating it."""
    return (1.0 - found.albedo) * (1.0 - found.evaporation)


def apply_air_temperature(climate, grid, cfg, land: np.ndarray,
                          described: Iterable[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Nudge the air over a described sand, locally; None when no region names one.

    The shift is the White Sands calibration scaled by how much more or less
    of the sunlight heats this ground than ordinary desert ground, and by the
    season's own sunshine here against White Sands' June. It applies with
    the region's soft edge and only as far as the ground is open and dry.
    """
    regions = surface_regions(grid, described)
    if not regions:
        return None
    land = np.asarray(land, dtype=bool)
    open_share = _provisional_dryness(cfg, climate, land)
    per_unit = np.zeros(land.shape)
    covered = np.zeros(land.shape, dtype=bool)
    for mask, key in regions:
        if not (mask & land).any():
            continue
        weight = _edge_weight(grid, mask) * open_share
        change = heating_share(BY_KEY[key]) - heating_share(REFERENCE)
        # A later region over an earlier one wins, as a later stroke would.
        per_unit = np.where(weight > 0, change * weight, per_unit)
        covered |= weight > 0
    if not covered.any():
        return {"applied": False, "regions": len(regions), "cells": 0,
                "note": "No described sand lies on open, dry ground yet."}

    reference = _reference_sunshine()
    scale = AIR_CHANGE_PER_HEATING_SHARE_C / max(reference, 1e-6)

    def shift(sunshine):
        value = per_unit * scale * np.asarray(sunshine, dtype=float)
        return np.clip(value, -AIR_CHANGE_LIMIT_C, AIR_CHANGE_LIMIT_C)

    phases = np.linspace(0.0, 1.0, max(1, len(climate.seasons)), endpoint=False)
    season_sun = [climate.insolation(climate.declination(ph), ph) for ph in phases]
    season_shift = [shift(sun) for sun in season_sun]
    for (name, season), delta in zip(climate.seasons.items(), season_shift):
        value = season.get("temperature")
        if isinstance(value, np.ndarray) and value.shape == delta.shape:
            season["temperature"] = (value + delta).astype(value.dtype, copy=False)
    stack = np.stack(season_sun)
    fields = {"temp_annual": shift(climate.q_annual),
              "temp_warmest": shift(stack.max(axis=0)),
              "temp_coldest": shift(stack.min(axis=0))}
    for name, delta in fields.items():
        value = getattr(climate, name)
        setattr(climate, name, (value + delta).astype(value.dtype, copy=False))
    warm = fields["temp_warmest"][covered]
    return {
        "applied": True,
        "regions": len(regions),
        "cells": int(covered.sum()),
        "summer_air_shift_c": [round(float(warm.min()), 2), round(float(warm.max()), 2)],
        "note": ("Air over a described sand was shifted locally, by the White "
                 "Sands measurement scaled to this ground's colour and this "
                 "season's sunshine; never more than "
                 f"{AIR_CHANGE_LIMIT_C:g} °C."),
    }


def ground_surface_map(grid, land: np.ndarray, biome_id: np.ndarray,
                       described: Iterable[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """The described ground per cell (a `MATERIALS` id, 0 for none), or None
    when no region names one. Only open, dry ground shows its sand."""
    regions = surface_regions(grid, described)
    if not regions:
        return None
    from .biomes import BIOME_INDEX
    open_dry = np.isin(np.asarray(biome_id),
                       [BIOME_INDEX[name] for name in OPEN_DRY_BIOMES]) & np.asarray(land, bool)
    out = np.zeros(np.shape(land), dtype=np.int8)
    for mask, key in regions:
        out[mask & open_dry] = MATERIAL_INDEX[key]
    return out


def dune_biomes(grid, land, biome_id, surface, described):
    """Recognize explicitly authored dune deserts, preserving all other ids.

    A sand colour alone does not establish dunes. The region must describe a
    dune field or sand sea, and the solved ground must already be desert.
    This saves a habitat class; the dune fields the winds raise, their types
    and drift, are world/dune_fields.py (which takes these as sand sources).
    """
    from .biomes import BIOME_INDEX
    from .region_briefs import region_mask, ground_regions
    out = np.asarray(biome_id).copy()
    if surface is None:
        return out
    desert = np.asarray(land, bool) & np.isin(out, [BIOME_INDEX[key] for key in
                                                  ("hot_desert", "cold_desert", "sand_dunes")])
    sand = np.isin(surface, [MATERIAL_INDEX[key] for key in
                             ("gypsum", "quartz", "golden", "red", "basalt")])
    for region, _ in ground_regions(described):
        if re.search(r"\b(?:dunes?|dunefields?|erg|sand seas?)\b", str(region.get("text") or ""), re.I):
            out[region_mask(grid, region) & desert & sand] = BIOME_INDEX["sand_dunes"]
    return out


def region_report(grid, surface: Optional[np.ndarray],
                  described: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What each described sand came to: how much open ground shows it."""
    if surface is None:
        return []
    from .region_briefs import region_mask, ground_regions
    rows = []
    area = np.asarray(getattr(grid, "cell_area_km2"))
    for region, key in ground_regions(described):
        mask = region_mask(grid, region) & (surface == MATERIAL_INDEX[key])
        rows.append({"id": region["id"], "surface": key,
                     "label": BY_KEY[key].label,
                     "open_ground_km2": round(float(area[mask].sum()), 0)})
    return rows


# ---------------------------------------------------------------------------
# Reading it back for one place
# ---------------------------------------------------------------------------

def cell_ground(*, surface_id: int, biome_key: str, latitude_deg: float,
                warmest_c: Optional[float], coldest_c: Optional[float],
                elevation_m: float, aridity: Optional[float],
                obliquity_deg: float = 23.44, stellar_flux_wm2: float = 1361.0,
                day_hours: float = 24.0, forcing=None) -> Optional[Dict[str, Any]]:
    """Midday and pre-dawn ground in summer and winter for one open, dry cell.

    None where the ground is not open and dry (a forest floor is shaded and
    damp, and none of this applies), or where the climate is missing.
    """
    found = cell_grounds([dict(
        surface_id=surface_id, biome_key=biome_key, latitude_deg=latitude_deg,
        warmest_c=warmest_c, coldest_c=coldest_c, elevation_m=elevation_m, aridity=aridity,
        obliquity_deg=obliquity_deg, stellar_flux_wm2=stellar_flux_wm2,
        day_hours=day_hours, forcing=forcing)])[0]
    if isinstance(found, Exception):
        raise found
    return found


def cell_grounds(requests: Sequence[Mapping[str, Any]]) -> List[Any]:
    """:func:`cell_ground` for many cells at once, each request its keyword
    arguments; each result is its reading, None, or the error it raised.

    Every cell's summer and winter days are stepped together
    (:func:`ground_day_nights`), so a book of dossiers pays numpy's per-call
    cost once rather than once per cell, and each reading is bit-for-bit
    the one :func:`cell_ground` makes alone.
    """
    plans: List[Any] = []
    for request in requests:
        try:
            plans.append(_ground_plan(**request))
        except Exception as error:  # noqa: BLE001 - given back as the reading's
            plans.append(error)
    cycles = [cycle for plan in plans if isinstance(plan, dict) for _season, cycle, _extra in plan["seasons"]]
    solved = iter(ground_day_nights(cycles))
    out: List[Any] = []
    for plan in plans:
        if not isinstance(plan, dict):
            out.append(plan)
            continue
        results = [next(solved) for _ in plan["seasons"]]
        failed = next((result for result in results if isinstance(result, Exception)), None)
        out.append(failed if failed is not None else _ground_rows(plan, results))
    return out


def _ground_plan(*, surface_id: int, biome_key: str, latitude_deg: float,
                 warmest_c: Optional[float], coldest_c: Optional[float],
                 elevation_m: float, aridity: Optional[float],
                 obliquity_deg: float = 23.44, stellar_flux_wm2: float = 1361.0,
                 day_hours: float = 24.0, forcing=None) -> Optional[Dict[str, Any]]:
    """One cell's two days, prepared to step (None: no reading here)."""
    found = material(surface_id)
    if found is None and biome_key not in OPEN_DRY_BIOMES:
        return None
    if warmest_c is None or coldest_c is None:
        return None
    ground = found or REFERENCE
    summer, winter = season_declinations(latitude_deg, obliquity_deg)
    dryness = float(dryness_from_aridity(0.5 if aridity is None else aridity))
    both = [ground, REFERENCE] if found is not None else [ground]
    seasons = []
    summer_phase = 0.5 if latitude_deg >= 0 else 0.0
    for season, decl, air in (("summer", summer, warmest_c), ("winter", winter, coldest_c)):
        phase = summer_phase if season == 'summer' else (summer_phase + 0.5) % 1.0
        flux = stellar_flux_wm2 if forcing is None else float(forcing.flux(phase))
        if forcing is not None:
            decl = float(forcing.declination_deg(phase))
        cycle = _cycle(both, latitude_deg, air, declination_deg=decl,
                       stellar_flux_wm2=flux,
                       elevation_m=elevation_m, dryness=dryness,
                       day_hours=day_hours,
                       surface_pressure_bar=1. if forcing is None else forcing.surface_pressure_bar,
                       gravity_ms2=REFERENCE_GRAVITY_MS2 if forcing is None else forcing.gravity_ms2)
        seasons.append((season, cycle, {"flux": flux, "decl": decl, "phase": phase}))
    return {"ground": ground, "found": found, "forcing": forcing, "seasons": seasons}


def _ground_rows(plan: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """A cell's reading from its two solved days."""
    ground, found, forcing = plan["ground"], plan["found"], plan["forcing"]
    rows = {}
    for (season, _cycle_plan, extra), result in zip(plan["seasons"], results):
        flux, decl, phase = extra["flux"], extra["decl"], extra["phase"]
        rows[season] = {
            "midday_c": round(float(result["max_c"][0]), 1),
            "predawn_c": round(float(result["min_c"][0]), 1),
            "range_c": round(float(result["max_c"][0] - result["min_c"][0]), 1),
            "air_max_c": round(float(result["air_max_c"][0]), 1),
            "air_min_c": round(float(result["air_min_c"][0]), 1),
        }
        if found is not None:
            rows[season]["ordinary_midday_c"] = round(float(result["max_c"][1]), 1)
            rows[season]["ordinary_predawn_c"] = round(float(result["min_c"][1]), 1)
        if forcing is not None:
            rows[season].update(stellar_flux_wm2=flux, declination_deg=decl, orbital_phase=phase)
            rows[season]['atmosphere'] = {key: float(result[key][0]) for key in
                ('local_pressure_bar', 'shortwave_transmissivity', 'sky_emissivity',
                 'transfer_day_wm2k', 'transfer_night_wm2k')}
            rows[season]['solver'] = {key: float(result[key][0]) for key in
                ('cycle_change_c', 'energy_residual_wm2', 'energy_accounting_error_wm2')}
            rows[season]['solver']['spinup_days'] = int(result['spinup_days'][0])
    summer_row = rows["summer"]
    underfoot = underfoot_words(summer_row["midday_c"])
    return {
        "surface": ground.key,
        "label": ground.label,
        "described": found is not None,
        "albedo": ground.albedo,
        "summer": rows["summer"],
        "winter": rows["winter"],
        "underfoot": underfoot,
        **({'forcing': forcing.evidence()} if forcing is not None else {}),
        "note": ("Ground (skin) temperature, derived from the season's air, the "
                 "sun and how much light this ground reflects; the climate "
                 "model itself solves seasons, not days and nights."
                 " The pressure response assumes dry-air composition and a "
                 "grey atmosphere; daily air swing, cloudiness and evaporation "
                 "are approximations, not a chemistry or boiling calculation."
                 + (" This reading pairs saved air-temperature extrema with "
                    "local summer and winter solstice sunlight." if forcing is not None else "")),
    }


def underfoot_words(midday_c: float, when: str = "at midday") -> str:
    """What a traveller feels on this ground at midday.

    ``when`` names the hour; a star that never moves has no midday, and its
    ground reads the same at every hour (fixed_light_ground).
    """
    if midday_c >= 65.0:
        return f"too hot to walk on {when}; burns bare skin in seconds"
    if midday_c >= 55.0:
        return f"punishing {when}; boots and rest in the shade"
    if midday_c >= 45.0:
        return f"hot underfoot {when}"
    return f"walkable {when}, even barefoot"


# ---------------------------------------------------------------------------
# A journey across it
# ---------------------------------------------------------------------------

#: Midday ground at or above this is a day a party walks at dawn and dusk and
#: shelters through the middle of it.
SCORCHING_GROUND_C = 60.0


def annotate_journey(world_dir: str, timeline: List[Dict[str, Any]],
                     phase_for_day) -> Optional[Dict[str, Any]]:
    """Add midday and pre-dawn ground to a journey's days ashore on open, dry
    ground; return a summary, or None when the route never crosses any.

    ``timeline`` rows are the weather planner's (lat, lon, at_sea,
    day_of_year, temperature_c); ``phase_for_day`` turns a day of the year
    into the orbital phase the climate solved its seasons at.
    """
    import os
    from .biomes import BIOMES
    from .manifest import read_json

    # This annotator may be called again on the same in-memory itinerary.
    # A missing/failed replacement must not leave earlier temperatures behind.
    for row in timeline:
        for key in ('ground', 'ground_midday_c', 'ground_predawn_c',
                    'ground_c', 'ground_light',
                    'ground_stellar_flux_wm2', 'ground_declination_deg',
                    'ground_pressure_bar', 'ground_energy_residual_wm2',
                    'ground_cycle_change_c', 'ground_spinup_days'):
            row.pop(key, None)
    ashore = [row for row in timeline if not row.get("at_sea")]
    if not ashore:
        return None
    path = os.path.join(world_dir, "world_data.npz")
    with np.load(path, allow_pickle=False) as data:
        if "biome_id" not in data.files:
            from .ground_forcing import ground_status
            return {'ground_status': ground_status('missing_biome')}
        biome = np.asarray(data["biome_id"])
        height, width = biome.shape
        fields = {name: np.asarray(data[name]) for name in
                  ("aridity", "elevation", "ground_surface") if name in data.files}
        from .config import load_saved_config
        from .ground_forcing import saved_ground_forcing, GROUND_READING_VERSION
        config, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
        from .orbit import saved_illumination
        light = saved_illumination(data)
        report = read_json(os.path.join(world_dir, "orbital_forcing.json"), {})
        legacy = report.get('orbital_state') if isinstance(report, dict) else None
        forcing = saved_ground_forcing(config, data, legacy)
    day_hours = config.day_length_hours
    fixed = light["illumination_mode"] == "fixed"

    chosen, materials, lats, airs, decls, heights, dryness, fluxes = [], [], [], [], [], [], [], []
    lons = []
    for row in ashore:
        r = min(height - 1, max(0, int((90.0 - float(row["lat"])) / 180.0 * height)))
        c = min(width - 1, max(0, int((float(row["lon"]) + 180.0) / 360.0 * width)))
        key = BIOMES[int(biome[r, c])][0] if 0 <= int(biome[r, c]) < len(BIOMES) else ""
        found = material(int(fields["ground_surface"][r, c])) if "ground_surface" in fields else None
        if found is None and key not in OPEN_DRY_BIOMES:
            continue
        phase = float(phase_for_day(float(row["day_of_year"])))
        chosen.append(row)
        materials.append(found or REFERENCE)
        lats.append(float(row["lat"]))
        lons.append(float(row["lon"]))
        airs.append(float(row["temperature_c"]))
        decls.append(float(forcing.declination_deg(phase)))
        fluxes.append(float(forcing.flux(phase)))
        heights.append(float(fields["elevation"][r, c]) if "elevation" in fields else 0.0)
        aridity = float(fields["aridity"][r, c]) if "aridity" in fields else 0.5
        dryness.append(float(dryness_from_aridity(aridity)))
    if not chosen:
        return None
    from .ground_forcing import ground_status
    if fixed:
        return _annotate_fixed_journey(chosen, materials, lats, lons, airs, heights,
                                       dryness, fluxes, light, forcing)
    try:
        result = ground_day_night(materials, np.array(lats), np.array(airs),
                                  declination_deg=np.array(decls),
                                  stellar_flux_wm2=np.array(fluxes), elevation_m=np.array(heights),
                                  dryness=np.array(dryness), day_hours=day_hours,
                                  surface_pressure_bar=forcing.surface_pressure_bar,
                                  gravity_ms2=forcing.gravity_ms2)
    except GroundCycleConvergenceError:
        # Optional underfoot estimates must not discard an otherwise valid
        # weather plan. No failed temperatures or zero hazard counts are saved.
        return {'ground_reading_version': GROUND_READING_VERSION,
                'ground_forcing': forcing.evidence(),
                'ground_status': ground_status('nonconverged')}
    scorching = 0.0
    for index, row in enumerate(chosen):
        midday = float(result["max_c"][index])
        row["ground_midday_c"] = round(midday, 0)
        row["ground_predawn_c"] = round(float(result["min_c"][index]), 0)
        row["ground"] = materials[index].label
        row['ground_stellar_flux_wm2'] = fluxes[index]
        row['ground_declination_deg'] = decls[index]
        row['ground_pressure_bar'] = float(result['local_pressure_bar'][index])
        row['ground_energy_residual_wm2'] = float(result['energy_residual_wm2'][index])
        row['ground_cycle_change_c'] = float(result['cycle_change_c'][index])
        row['ground_spinup_days'] = int(result['spinup_days'][index])
        if midday >= SCORCHING_GROUND_C:
            scorching += 1.0
    hottest = float(result["max_c"].max())
    worst = chosen[int(result["max_c"].argmax())]
    return {
        'ground_status': ground_status('available'),
        'ground_reading_version': GROUND_READING_VERSION,
        'ground_forcing': forcing.evidence(),
        "ground_days": len(chosen),
        "scorching_ground_days": int(scorching),
        "hottest_ground_c": round(hottest, 0),
        "hottest_ground": worst["ground"],
        "underfoot": underfoot_words(hottest),
    }


#: The hour a fixed star's ground is read at: all of them.
FIXED_LIGHT_HOUR = "at every hour"


def _annotate_fixed_journey(chosen, materials, lats, lons, airs, heights,
                            dryness, fluxes, light, forcing) -> Dict[str, Any]:
    """A journey's ground under a star that never moves (fixed_light_ground).

    Each day ashore gets the one steady ground temperature of its place under
    clear skies, and the band of light it walks in; there is no midday and
    no pre-dawn to report.
    """
    from .fixed_light_ground import light_band, stellar_elevation_deg, steady_ground
    from .ground_forcing import ground_status, GROUND_READING_VERSION
    elevation = stellar_elevation_deg(np.array(lats), np.array(lons),
                                      light["substellar_lat_deg"], light["substellar_lon_deg"])
    result = steady_ground(materials, elevation, np.array(airs),
                           stellar_flux_wm2=np.array(fluxes), elevation_m=np.array(heights),
                           dryness=np.array(dryness),
                           surface_pressure_bar=forcing.surface_pressure_bar,
                           gravity_ms2=forcing.gravity_ms2)
    scorching = 0
    for index, row in enumerate(chosen):
        ground = float(result["ground_c"][index])
        row["ground_c"] = round(ground, 0)
        row["ground_light"] = light_band(float(elevation[index]))
        row["ground"] = materials[index].label
        row['ground_stellar_flux_wm2'] = fluxes[index]
        row['ground_pressure_bar'] = float(result['local_pressure_bar'][index])
        if ground >= SCORCHING_GROUND_C:
            scorching += 1
    hottest = float(result["ground_c"].max())
    worst = chosen[int(result["ground_c"].argmax())]
    return {
        'ground_status': ground_status('available'),
        'ground_reading_version': GROUND_READING_VERSION,
        'ground_forcing': forcing.evidence(),
        "ground_light": "fixed",
        "ground_days": len(chosen),
        "scorching_ground_days": scorching,
        "hottest_ground_c": round(hottest, 0),
        "hottest_ground": worst["ground"],
        "underfoot": underfoot_words(hottest, FIXED_LIGHT_HOUR),
    }


def tint_pixels(rgb: np.ndarray, ids: np.ndarray, mask: np.ndarray,
                strength: float) -> np.ndarray:
    """Blend a picture toward each described sand's colour.

    ``ids`` are `MATERIALS` ids sampled to the picture (0 is none) and
    ``mask`` how much of each pixel may take it (land, not snow), 0..1.
    """
    ids = np.asarray(ids, dtype=np.int64)
    palette = np.array([(0, 0, 0)] + [m.colour for m in MATERIALS], dtype=np.float64)
    weight = (strength * (ids > 0) * np.asarray(mask, dtype=np.float64))[..., None]
    return rgb * (1.0 - weight) + palette[np.clip(ids, 0, len(MATERIALS))] * weight
