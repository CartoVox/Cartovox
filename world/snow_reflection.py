"""Versioned season-mean snow reflection proxy, not a measured surface albedo.

Uniform snowfall and melt capacity reconstruct S(t)=max(S0+t*(P-C),0).
Its endpoints match the production add-before-melt recurrence. Integrating the
existing 10–200 mm water-equivalent smoothstep over that trajectory prevents
year-end storage from standing in for every season's white surface.
"""
import numpy as np

MODEL_VERSION = 1
SEASONS = ('midwinter', 'spring', 'midsummer', 'autumn')
FIELDS = tuple(f'snow_reflection_{name}_fraction' for name in SEASONS)
ANNUAL_FIELD = 'snow_reflection_annual_fraction'
VERSION_FIELD = 'snow_reflection_model_version'


def reflection_fraction(storage):
    t = np.clip((np.asarray(storage, dtype=float) - 10.) / 190., 0., 1.)
    return t*t*(3.-2.*t)


def mean_reflection(initial, potential_change):
    """Exact integral of the proxy over a linear seasonal storage trajectory.

    Two-point Gaussian quadrature integrates the transition's cubic exactly;
    full cover is integrated separately. No subtraction of near-equal large
    antiderivatives, no interpolation across an accumulating year's seam.
    """
    initial, delta = np.broadcast_arrays(np.asarray(initial, dtype=float),
                                          np.asarray(potential_change, dtype=float))
    if (not np.isfinite(initial).all() or not np.isfinite(delta).all()
            or (initial < 0).any()):
        raise ValueError('Snow reflection needs finite nonnegative initial storage and finite potential change')
    with np.errstate(over='ignore', invalid='ignore'):
        finite = np.isfinite(initial + delta).all()
    if not finite:
        raise ValueError('Snow reflection trajectory exceeded finite numeric range')
    u, v = (initial-10.)/190., delta/190.
    lower = np.divide(-u, v, out=np.zeros_like(u), where=v != 0)
    upper = np.divide(1.-u, v, out=np.zeros_like(u), where=v != 0)
    left = np.clip(np.minimum(lower, upper), 0., 1.)
    right = np.clip(np.maximum(lower, upper), 0., 1.)
    width = right-left
    middle = u+v*(left+right)/2.
    offset = v*width/(2.*np.sqrt(3.))
    def cubic(t):
        t = np.clip(t, 0., 1.)
        return t*t*(3.-2.*t)
    transition = width*(cubic(middle-offset)+cubic(middle+offset))/2.
    full = np.where(v > 0., 1.-np.clip(upper, 0., 1.), np.clip(upper, 0., 1.))
    return np.where(v == 0., reflection_fraction(initial), np.clip(transition+full, 0., 1.))


def seasonal_reflection(snowfall_mm, melt_capacity_mm, initial_storage_mm):
    """Return owned, read-only season means from an explicit snow starting state."""
    from .snow_cycle import _inputs, advance_snow
    from . import hydro_kernel
    # The same loop compiled, exact (PERF-S7c); it refuses whatever the
    # NumPy below would raise on.
    compiled = hydro_kernel.snow_reflection(snowfall_mm, melt_capacity_mm, initial_storage_mm)
    if compiled is not None:
        compiled.setflags(write=False)
        return compiled
    snowfall, capacity = _inputs(snowfall_mm, melt_capacity_mm)
    # Reuse the finite-state shape/nonnegativity checks without changing their law.
    state = advance_snow(snowfall[:1], capacity[:1], initial_storage_mm).initial_storage_mm.copy()
    result = np.empty_like(snowfall)
    for i, (inflow, potential) in enumerate(zip(snowfall, capacity)):
        result[i] = mean_reflection(state, inflow-potential)
        charged = state+inflow
        state = charged-np.minimum(charged, potential)
    result.setflags(write=False)
    return result


def saved_reflection(fields, shape, *, validate_only=False):
    """Read a complete native group; missing legacy evidence is not invented."""
    names = set(fields)
    present = names & {*FIELDS, ANNUAL_FIELD, VERSION_FIELD}
    if not present:
        return None
    if VERSION_FIELD not in names:
        raise ValueError('Saved snow reflection fields require their model version')
    version = np.asarray(fields[VERSION_FIELD])
    if version.shape != () or version.dtype.kind not in 'iu' or int(version) != MODEL_VERSION:
        raise ValueError('Saved snow reflection model version must be 1')
    annual = ANNUAL_FIELD in names
    if annual and names & set(FIELDS):
        raise ValueError('Saved snow reflection cannot mix annual and seasonal groups')
    required = (ANNUAL_FIELD,) if annual else FIELDS
    missing = set(required)-names
    if missing:
        raise ValueError('Saved snow reflection group is incomplete: '+', '.join(sorted(missing)))
    arrays = []
    for name in required:
        values = np.asarray(fields[name])
        if (values.shape != shape or values.dtype.kind not in 'iuf'
                or not np.isfinite(values).all() or (values < 0).any() or (values > 1).any()):
            raise ValueError(f'Saved {name} must be a finite native-grid fraction from 0 to 1')
        arrays.append(values)
    if validate_only:
        return None
    result = np.stack(arrays if not annual else arrays*len(SEASONS)).astype(float)
    result.setflags(write=False)
    return result


def saved_reflection_issue(world_dir):
    from .freshness import stat_stamp
    import os
    path = os.path.realpath(os.path.join(world_dir, 'world_data.npz'))
    return _saved_issue(path, stat_stamp(path))


from functools import lru_cache


@lru_cache(maxsize=16)
def _saved_issue(path, stamp):
    """Keep only the validation result, never the large archive grids."""
    del stamp
    import zipfile
    try:
        with np.load(path, allow_pickle=False) as data:
            # Most legacy worlds have no group; avoid decompressing their land.
            if set(data.files) & {*FIELDS, ANNUAL_FIELD, VERSION_FIELD}:
                saved_reflection(data, np.asarray(data['land']).shape, validate_only=True)
    except (ValueError, KeyError, OSError, EOFError, zipfile.BadZipFile) as error:
        return str(error)
    return None
