"""Read guards for saved seasonal grids; never repair or invent observations.

Legacy readers support full-size and compressed frames, including noninteger
resampling. Required frames must nevertheless be finite real grids with one
shared shape. This is a reader contract, not the stricter current save schema.
"""

from functools import lru_cache
import os
import zipfile

import numpy as np

from .field_schema import SEASONAL_FIELDS
from .freshness import stat_stamp

_RAIN_FIELDS = frozenset(name for name in SEASONAL_FIELDS if name.endswith("_precip_raw"))


def frame_version(fields):
    """Missing marker identifies the original cropped-block storage method."""
    if "seasonal_frame_version" not in fields:
        return 1
    value = np.asarray(fields["seasonal_frame_version"])
    if value.shape != () or value.dtype.kind not in "iu" or int(value) not in (1, 2):
        raise ValueError("Saved seasonal frame version must be 1 or 2")
    return int(value)


def _metadata(fields, name):
    try:
        values = np.asarray(fields[name])
    except KeyError:
        return (), f"Saved seasonal field {name} is missing."
    except (ValueError, TypeError, OSError, EOFError, zipfile.BadZipFile):
        return (), f"Saved seasonal field {name} cannot be read."
    if (values.ndim != 2 or not values.size
            or values.dtype.kind not in "iuf" or not np.isfinite(values).all()):
        return values.shape, (
            f"Saved seasonal field {name} must be a finite real, nonempty "
            "two-dimensional grid.")
    return values.shape, None


def _issue(metadata, names):
    shape = None
    first = None
    for name in sorted(set(names) & set(SEASONAL_FIELDS)):
        dimensions, error = metadata.get(
            name, ((), f"Saved seasonal field {name} is missing."))
        if error:
            return error
        if shape is not None and dimensions != shape:
            return (f"Saved seasonal fields {first} and {name} have different "
                    "grid shapes; they cannot describe the same seasonal samples.")
        shape, first = dimensions, name
    return None


def _integer_scale_issue(shape, native):
    if (len(native) != 2 or min(native) < 1 or native[0] % shape[0]
            or native[1] % shape[1]
            or native[0] // shape[0] != native[1] // shape[1]):
        return ("Saved seasonal grids for Monsoon must divide the main grid "
                "evenly by the same factor in both dimensions.")
    return None


def validate_seasonal_fields(fields, names, *, require_integer_scale=False):
    """Reject malformed inputs before resampling, stacking or classification."""
    names = set(names) & set(SEASONAL_FIELDS)
    issue = _issue({name: _metadata(fields, name) for name in names}, names)
    if not issue and names and require_integer_scale:
        issue = _integer_scale_issue(
            np.asarray(fields[sorted(names)[0]]).shape,
            np.asarray(fields["elevation"]).shape)
    if issue:
        raise ValueError(issue)


@lru_cache(maxsize=16)
def _saved_metadata(path, stamp):
    del stamp
    with np.load(path, allow_pickle=False) as data:
        # Keep only small immutable records; do not retain the climate arrays.
        native = np.asarray(data["elevation"]).shape if "elevation" in data.files else ()
        records = tuple((name, _metadata(data, name)) for name in SEASONAL_FIELDS
                        if name in data.files)
        rain_issue = None
        if _issue(dict(records), _RAIN_FIELDS) is None:
            try:
                from .grid_sampling import linear_grid
                raw = np.stack([np.asarray(data[name], dtype=float) for name in sorted(_RAIN_FIELDS)])
                annual = linear_grid(data["precip_annual"], raw.shape[1:])
                unsupported = (annual > 0) & ~(raw > 0).any(axis=0)
                if unsupported.any():
                    rain_issue = (
                        "Annual rainfall is positive but seasonal samples supply no rainfall "
                        f"pattern at {int(unsupported.sum())} cell(s)")
            except (KeyError, ValueError, TypeError, OSError, EOFError, zipfile.BadZipFile):
                rain_issue = "Annual rainfall cannot support the saved seasonal rainfall interpretation."
        return native, records, rain_issue


def saved_seasonal_issue(world_dir, names, *, optional_group=(),
                         require_integer_scale=False):
    names = set(names) & set(SEASONAL_FIELDS)
    if not names and not optional_group:
        return None
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    try:
        native, records, rain_issue = _saved_metadata(path, stat_stamp(path))
        metadata = dict(records)
    except (OSError, EOFError, ValueError, TypeError, zipfile.BadZipFile):
        return "The saved seasonal archive cannot be read."
    if optional_group and set(optional_group).issubset(metadata):
        names.update(optional_group)
    issue = _issue(metadata, names)
    if not issue and _RAIN_FIELDS.issubset(names):
        issue = rain_issue
    if not issue and names and require_integer_scale:
        issue = _integer_scale_issue(metadata[sorted(names)[0]][0], native)
    return issue
