"""Remove isolated single-cell height spikes before smoothing or upsampling.

A sub-cell volcano -- a hotspot shield narrower than one grid cell -- lands
its whole height on one cell. The map's smooth resampling then draws it as a
clean radial bump: a nipple standing on the sea floor. Real DEM work calls
this despiking: a cell far above the median of its neighbours, with no ridge
or chain of comparable cells beside it, is a data artefact and takes the
neighbourhood's value.

The test is deliberately conservative so real relief survives:

* the cell must be a strict local maximum;
* it must stand above the neighbours' median by a robust threshold
  (``sigma`` times the MAD, never less than ``min_prominence_m``);
* at most one neighbour may itself stand well above that median, so a ridge
  crest or a chain of peaks is not mistaken for a spike;
* it is replaced by the neighbours' median, not their mean, so a spike beside
  a slope takes the slope's value.
"""
from __future__ import annotations

import numpy as np

#: The smallest bump that can be a spike rather than a cell of real relief.
MIN_PROMINENCE_M = 250.0
#: How many robust deviations above the neighbourhood median a spike stands.
SIGMA = 6.0
#: 1.4826 * MAD is the standard robust estimate of a normal sigma.
MAD_SCALE = 1.4826


def _neighbours(z: np.ndarray) -> np.ndarray:
    """The eight neighbours of every cell, longitude wrapping at the seam."""
    left = np.roll(z, 1, axis=1)
    right = np.roll(z, -1, axis=1)
    up = np.vstack([z[:1], z[:-1]])
    down = np.vstack([z[1:], z[-1:]])
    return np.stack([
        np.roll(up, 1, axis=1), up, np.roll(up, -1, axis=1),
        left, right,
        np.roll(down, 1, axis=1), down, np.roll(down, -1, axis=1),
    ])


def despike(elevation, passes: int = 2, *,
            min_prominence_m: float = MIN_PROMINENCE_M,
            sigma: float = SIGMA, sea_level: float | None = None) -> np.ndarray:
    """Return ``elevation`` with isolated outlier cells replaced by their
    neighbourhood's median. The input is not modified.

    ``sea_level``: where the coast is known (an imported heightfield), a cell
    above it whose neighbourhood lies at or below it is an island, not a
    spike, and is kept: replaced by the sea floor's median it sank, and an
    island the author confirmed in review went with it."""
    z = np.asarray(elevation, dtype=np.float64).copy()
    for _ in range(max(1, int(passes))):
        stack = _neighbours(z)
        median = np.median(stack, axis=0)
        mad = np.median(np.abs(stack - median), axis=0)
        robust_sigma = MAD_SCALE * mad
        prominence = z - median
        # A neighbour counts as "part of the edifice" when it too stands well
        # above the neighbourhood median; a ridge crest has two or more.
        high = (stack > median) & (stack > median + np.maximum(
            min_prominence_m * 0.5, 2.0 * robust_sigma))
        isolated = high.sum(axis=0) <= 1
        outlier = ((z > stack.max(axis=0))
                   & (prominence > np.maximum(min_prominence_m, sigma * robust_sigma))
                   & isolated)
        if sea_level is not None:
            outlier &= ~((z > sea_level) & (median <= sea_level))
        if not outlier.any():
            break
        z[outlier] = median[outlier]
    return z
