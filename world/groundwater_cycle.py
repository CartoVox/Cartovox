"""Periodic shallow groundwater for the existing recharge-then-drain model.

Recharge depths are mm per season, weights are fractions of a year and the
recession coefficient is per year. This is an exact cyclic initialization of
that discrete model, not a new continuous recharge or physical aquifer model.
"""
from dataclasses import dataclass

import numpy as np


MODEL_VERSION = 2


@dataclass(frozen=True)
class GroundwaterCycle:
    initial_storage_mm: np.ndarray
    final_storage_mm: np.ndarray
    baseflow_mm: np.ndarray


def periodic_groundwater(recharge_mm, season_weights, recession_per_year):
    """Solve the affine annual storage map without a fixed spin-up count.

    A season adds its recharge and then drains a fraction 1-exp(-k*w).
    Composing the seasons gives G_end=exp(-k)*G_start+B, so the repeating
    start is B/(1-exp(-k)). expm1 preserves the small-k denominator.
    """
    recharge = np.array(recharge_mm, dtype=float, copy=True)
    weights = np.asarray(season_weights, dtype=float)
    k = np.asarray(recession_per_year, dtype=float)
    if (recharge.ndim < 1 or not recharge.shape[0]
            or not np.isfinite(recharge).all() or (recharge < 0).any()):
        raise ValueError('Groundwater recharge must be finite nonnegative seasonal depths')
    if (weights.shape != (recharge.shape[0],) or not np.isfinite(weights).all()
            or (weights <= 0).any()
            or not np.isclose(weights.sum(), 1., rtol=0., atol=1e-12)):
        raise ValueError('Groundwater season weights must be positive and sum to one year')
    if k.shape != () or not np.isfinite(k) or k <= 0:
        raise ValueError('Periodic groundwater requires a finite positive recession coefficient')
    # Use the actual supplied duration sum in both the affine composition and
    # its denominator, even within the allowed weight-rounding tolerance.
    drainage = -np.expm1(-float(k) * weights)
    storage = np.zeros(recharge.shape[1:])
    with np.errstate(over='ignore', divide='ignore', invalid='ignore'):
        for inflow, fraction in zip(recharge, drainage):
            charged = storage + inflow
            storage = charged - charged * fraction
        initial = storage / -np.expm1(-float(k) * float(weights.sum()))
        storage = initial.copy()
        baseflow = np.empty_like(recharge)
        for index, fraction in enumerate(drainage):
            charged = storage + recharge[index]
            baseflow[index] = charged * fraction
            storage = charged - baseflow[index]
    for value in (initial, storage, baseflow):
        if not np.isfinite(value).all():
            raise ValueError('Periodic groundwater exceeded finite numeric range')
        value.setflags(write=False)
    return GroundwaterCycle(initial, storage, baseflow)
