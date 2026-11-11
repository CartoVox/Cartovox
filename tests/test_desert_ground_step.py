"""The ground's day-and-night solver reads exactly as its plain form.

`ground_day_night` steps a column of ground thousands of times per reading,
so its loop is written for numpy's per-call cost (in place, through views,
the skin's gain kept negated). This holds it bit-for-bit to the plain form
it replaced, the one written the way the physics reads.
"""
import math

import numpy as np
import pytest

from world import desert_ground as ground


def _plain_cycle(column, steps, air, absorbed, back, emissivity, transfer_day,
                 transfer_night, conductivity, dz, dt, capacity):
    """One day of the column, written plainly (the solver before 2026-11-11)."""
    surface = np.empty((column.shape[0], steps))
    net_sum = np.zeros(column.shape[0])
    for step in range(steps):
        top = column[:, 0]
        air_now = air[:, step]
        transfer = np.where(top > air_now, transfer_day, transfer_night)
        net = (absorbed[:, step] + back[:, step]
               - emissivity * ground.STEFAN_BOLTZMANN * top ** 4
               - transfer * (top - air_now))
        flux = conductivity[:, None] * np.diff(column, axis=1) / dz
        gain = np.zeros_like(column)
        gain[:, 0] = net + flux[:, 0]
        gain[:, 1:-1] = flux[:, 1:] - flux[:, :-1]
        gain[:, -1] = -flux[:, -1]
        column = column + dt * gain / capacity
        surface[:, step] = column[:, 0]
        net_sum += net
    return column, surface, net_sum


@pytest.mark.parametrize("materials, latitude, air, kwargs", [
    ((0, None), 24.0, 31.0, dict(declination_deg=20.0, elevation_m=300.0, dryness=0.9)),
    ((None,), -38.0, 12.0, dict(declination_deg=-23.0, elevation_m=2400.0, dryness=0.4,
                                day_hours=30.0, surface_pressure_bar=0.7)),
    ((1, None), 61.0, -4.0, dict(declination_deg=5.0, stellar_flux_wm2=1200.0, dryness=1.0,
                                 day_hours=12.0)),
])
def test_the_reading_matches_the_plain_solver_bit_for_bit(materials, latitude, air, kwargs):
    chosen = [ground.REFERENCE if index is None else ground.MATERIALS[index] for index in materials]
    fast = ground.ground_day_night(chosen, latitude, air, **kwargs)
    plain = _plain_ground_day_night(chosen, latitude, air, **kwargs)
    assert fast.keys() == plain.keys()
    for key in fast:
        assert np.asarray(fast[key]).tobytes() == np.asarray(plain[key]).tobytes(), key


def _plain_ground_day_night(materials, latitude_deg, air_mean_c, *, declination_deg,
                            stellar_flux_wm2=1361.0, elevation_m=0.0, dryness=1.0,
                            day_hours=24.0, surface_pressure_bar=1.0,
                            gravity_ms2=ground.REFERENCE_GRAVITY_MS2):
    """`ground_day_night` as it was written before 2026-11-11, plain time step and all."""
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
    atmosphere = ground.ground_atmosphere(points(air_mean_c), height, dry,
                                          points(surface_pressure_bar), points(gravity_ms2))
    transmit = atmosphere['shortwave_transmissivity']
    sky = atmosphere['sky_emissivity']
    transfer_day = atmosphere['transfer_day_wm2k']
    transfer_night = atmosphere['transfer_night_wm2k']
    air_swing = 9.0 + 9.0 * dry
    conductivity = inertia ** 2 / ground.HEAT_CAPACITY
    diffusivity = conductivity / ground.HEAT_CAPACITY
    omega = 2.0 * math.pi / day_s
    damping = np.sqrt(2.0 * diffusivity / omega)
    layers = 24
    depth = np.concatenate([[0.0], np.cumsum(0.12 * 1.05 ** np.arange(layers - 1))])
    depth *= 5.0 / depth[-1]
    z = depth[None, :] * damping[:, None]
    dz = np.diff(z, axis=1)
    limit = float(0.4 * np.min(dz[:, 0] ** 2 / diffusivity))
    noon = np.clip(np.cos(lat - decl), 0.0, None)
    noon_absorbed = ((1.0 - albedo) * (1.0 - evaporation) * stellar_flux * transmit * noon)
    air_hot = air_mean + air_swing / 2.0
    hottest = np.maximum((noon_absorbed / (emissivity * ground.STEFAN_BOLTZMANN)
                          + sky * air_hot ** 4) ** 0.25, air_hot)
    exchange = (np.maximum(transfer_day, transfer_night)
                + 4.0 * emissivity * ground.STEFAN_BOLTZMANN * hottest ** 3)
    skin_rate = (conductivity / dz[:, 0] + exchange) / (ground.HEAT_CAPACITY * dz[:, 0] / 2.0)
    limit = min(limit, float(ground.STEP_EXCHANGE_LIMIT / np.max(skin_rate)))
    steps = int(math.ceil(day_s / limit))
    dt = day_s / steps
    capacity = np.empty((count, layers))
    capacity[:, 0] = ground.HEAT_CAPACITY * dz[:, 0] / 2.0
    capacity[:, 1:-1] = ground.HEAT_CAPACITY * (dz[:, :-1] + dz[:, 1:]) / 2.0
    capacity[:, -1] = ground.HEAT_CAPACITY * dz[:, -1] / 2.0
    hours = (np.arange(steps) + 0.5) * dt / day_s * 24.0
    hour_angle = 2.0 * math.pi * (hours / 24.0 - 0.5)
    sun = np.clip(np.sin(lat)[:, None] * np.sin(decl)[:, None]
                  + (np.cos(lat) * np.cos(decl))[:, None] * np.cos(hour_angle)[None, :], 0.0, None)
    absorbed = ((1.0 - albedo) * (1.0 - evaporation) * stellar_flux * transmit)[:, None] * sun
    air = air_mean[:, None] + (air_swing / 2.0)[:, None] * np.cos(
        2.0 * math.pi * (hours - 15.0) / 24.0)[None, :]
    back = (emissivity * sky)[:, None] * ground.STEFAN_BOLTZMANN * air ** 4
    mean_input = absorbed.mean(axis=1) + back.mean(axis=1)
    mean_transfer = (transfer_day + transfer_night) / 2.
    lo, hi = np.zeros(count), hottest.copy()
    for _ in range(48):
        mid = (lo + hi) / 2.
        balance = (mean_input - emissivity * ground.STEFAN_BOLTZMANN * mid ** 4
                   - mean_transfer * (mid - air_mean))
        lo = np.where(balance > 0, mid, lo)
        hi = np.where(balance > 0, hi, mid)
    column = np.repeat(((lo + hi) / 2.)[:, None], layers, axis=1)
    for day in range(ground.MAX_SPIN_UP_DAYS):
        start_column = column.copy()
        column, surface, net_sum = _plain_cycle(column, steps, air, absorbed, back, emissivity,
                                                transfer_day, transfer_night, conductivity,
                                                dz, dt, capacity)
        residual = net_sum / steps
        change = np.max(np.abs(column - start_column), axis=1)
        storage = np.sum(capacity * (column - start_column), axis=1)
        accounting_error = storage / day_s - residual
        if (day + 1 >= ground.SPIN_UP_DAYS and np.all(change <= ground.CYCLE_TOLERANCE_C)
                and np.all(np.abs(residual) <= ground.ENERGY_TOLERANCE_WM2)):
            break
        if day + 1 < ground.MAX_SPIN_UP_DAYS:
            sensitivity = (mean_transfer
                           + 4 * emissivity * ground.STEFAN_BOLTZMANN * surface.mean(axis=1) ** 3)
            column += np.maximum(residual / sensitivity, 1. - column.min(axis=1))[:, None]
    else:
        raise ground.GroundCycleConvergenceError('did not converge')
    peak = surface.argmax(axis=1)
    return {
        "max_c": surface.max(axis=1) - 273.15,
        "min_c": surface.min(axis=1) - 273.15,
        "mean_c": surface.mean(axis=1) - 273.15,
        "air_max_c": air.max(axis=1) - 273.15,
        "air_min_c": air.min(axis=1) - 273.15,
        "peak_hour": hours[peak] * (day_s / (24.0 * 3600.0)),
        **atmosphere,
        'spinup_days': np.full(count, day + 1),
        'cycle_change_c': change,
        'energy_residual_wm2': residual,
        'energy_accounting_error_wm2': accounting_error,
    }


#: Cells as a book of dossiers asks for them: described sands and plain
#: desert, both hemispheres, high and low, dry and damp, a long day.
CELLS = [
    dict(surface_id=1, biome_key="hot_desert", latitude_deg=23.0, warmest_c=34.0,
         coldest_c=14.0, elevation_m=200.0, aridity=0.1),
    dict(surface_id=0, biome_key="hot_desert", latitude_deg=-27.5, warmest_c=30.0,
         coldest_c=9.0, elevation_m=900.0, aridity=0.3),
    dict(surface_id=0, biome_key="cold_desert", latitude_deg=44.0, warmest_c=22.0,
         coldest_c=-12.0, elevation_m=2600.0, aridity=None),
    dict(surface_id=2, biome_key="semi_arid", latitude_deg=-8.0, warmest_c=29.0,
         coldest_c=24.0, elevation_m=0.0, aridity=0.6, day_hours=31.0),
    dict(surface_id=0, biome_key="taiga", latitude_deg=60.0, warmest_c=15.0,
         coldest_c=-20.0, elevation_m=100.0, aridity=0.9),
    dict(surface_id=0, biome_key="hot_desert", latitude_deg=12.0, warmest_c=None,
         coldest_c=None, elevation_m=10.0, aridity=0.2),
]


def test_cells_read_together_are_each_the_reading_made_alone():
    """The Foundry module reads every place's ground in one batch; each cell's
    days still take their own steps and warm-up, to the bit."""
    alone = []
    for cell in CELLS:
        try:
            alone.append(ground.cell_ground(**cell))
        except ValueError as error:
            alone.append(error)
    together = ground.cell_grounds(CELLS)
    assert len(together) == len(CELLS)
    for single, batched in zip(alone, together):
        assert repr(single) == repr(batched)
    assert together[4] is None and together[5] is None
    assert together[0]["summer"]["ordinary_midday_c"] != together[0]["summer"]["midday_c"]


def test_days_stepped_together_match_each_day_stepped_alone():
    chosen = [[ground.MATERIALS[0], ground.REFERENCE], [ground.REFERENCE], [ground.MATERIALS[2]]]
    calls = [dict(latitude_deg=24.0, air_mean_c=31.0, declination_deg=20.0, elevation_m=300.0,
                  dryness=0.9, stellar_flux_wm2=1361.0, day_hours=24.0, surface_pressure_bar=1.0,
                  gravity_ms2=ground.REFERENCE_GRAVITY_MS2),
             dict(latitude_deg=-38.0, air_mean_c=12.0, declination_deg=-23.0, elevation_m=2400.0,
                  dryness=0.4, stellar_flux_wm2=1361.0, day_hours=24.0, surface_pressure_bar=0.7,
                  gravity_ms2=ground.REFERENCE_GRAVITY_MS2),
             dict(latitude_deg=61.0, air_mean_c=-4.0, declination_deg=5.0, elevation_m=0.0,
                  dryness=1.0, stellar_flux_wm2=1200.0, day_hours=24.0, surface_pressure_bar=1.0,
                  gravity_ms2=ground.REFERENCE_GRAVITY_MS2)]
    alone = [ground.ground_day_night(materials, **call) for materials, call in zip(chosen, calls)]
    together = ground.ground_day_nights([
        ground._cycle(materials, call["latitude_deg"], call["air_mean_c"],
                      **{key: value for key, value in call.items()
                         if key not in ("latitude_deg", "air_mean_c")})
        for materials, call in zip(chosen, calls)])
    # They warm up over different numbers of days, and still match.
    assert len({int(result["spinup_days"][0]) for result in alone}) > 1
    for single, batched in zip(alone, together):
        assert single.keys() == batched.keys()
        for key in single:
            assert np.asarray(single[key]).tobytes() == np.asarray(batched[key]).tobytes(), key
