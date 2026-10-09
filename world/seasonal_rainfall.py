"""One annual-total contract for interpretations of four seasonal samples."""

import numpy as np


def _real(values):
    array = np.asarray(values)
    if array.dtype.kind not in "iuf":
        raise ValueError("Rainfall samples and durations must be real numeric values")
    return np.asarray(array, dtype=float)


def season_weights(values=None):
    """Normalize durations without replacing invalid evidence with quarters."""
    weights = np.full(4, .25) if values is None else _real(values)
    if (weights.shape != (4,) or not np.isfinite(weights).all()
            or (weights < 0).any() or not (weights > 0).any()):
        raise ValueError("Season weights must be four finite nonnegative durations with positive total")
    weights = weights / weights.max()
    return weights / weights.sum()


def precip_rates(seasonal_raw, precip_annual, weights=None):
    """Annualized mm/year rates whose duration-weighted mean is annual rain.

    Relative solver units may be arbitrarily small or large. Normalize their
    magnitude before division; an epsilon floor would erase real rainfall.
    Preserve the readers' nonnegative clipping of interpolated rainfall, but
    never substitute a seasonal pattern when none supports positive annual rain.
    """
    raw = _real(seasonal_raw)
    annual = _real(precip_annual)
    if raw.shape != (4,) + annual.shape:
        raise ValueError("Four seasonal rainfall samples must share the annual rainfall shape")
    if not np.isfinite(raw).all() or not np.isfinite(annual).all():
        raise ValueError("Seasonal and annual rainfall must be finite")
    raw, annual = np.maximum(raw, 0.), np.maximum(annual, 0.)
    weights = season_weights(weights)
    magnitude = raw.max(axis=0)
    ratios = np.divide(raw, magnitude, out=np.zeros_like(raw), where=magnitude > 0)
    mean = np.tensordot(weights, ratios, axes=(0, 0))
    unsupported = (annual > 0) & (mean == 0)
    if np.any(unsupported):
        raise ValueError(
            f"Annual rainfall is positive but seasonal samples supply no rainfall pattern "
            f"at {int(np.count_nonzero(unsupported))} cell(s)")
    with np.errstate(over="ignore", invalid="ignore"):
        scale = np.divide(annual, mean, out=np.zeros_like(annual), where=mean > 0)
        rates = ratios * scale
    if not np.isfinite(rates).all():
        raise ValueError("Seasonal rainfall rates cannot be represented as finite values")
    return rates
