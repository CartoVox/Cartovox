"""Reuse exact geographic raster blocks before overlays and PNG encoding.

Callers supply completed shading and coast stencils, so a neighbour's edit
invalidates every affected block. Global vector overlays are drawn afterward.
The final PNG encoder still receives the same complete image in the same order.
"""
from pathlib import Path
import os
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

import numpy as np

from .publication_reuse import fingerprint, renderer_identity
from .windows_safe import replace_file

TILE = 128
MAX_BYTES = 64 * 1024**2


def _sphere_block(fields, top, left, height, width, halo):
    """Read a spherical block and its stencil, using Grid.roll_y's pole rule."""
    h, w = next(iter(fields.values())).shape[:2]
    bottom, right = top + height + halo, left + width + halo
    if top >= halo and left >= halo and bottom <= h and right <= w:
        return {name: value[top - halo:bottom, left - halo:right] for name, value in fields.items()}
    rows = np.arange(top - halo, bottom)
    cols = np.arange(left - halo, right)
    reflected = (rows < 0) | (rows >= h)
    rows = np.where(rows < 0, -1 - rows, np.where(rows >= h, 2 * h - 1 - rows, rows))
    cols = (cols[None, :] - reflected[:, None] * (w // 2)) % w
    return {name: value[rows[:, None], cols] for name, value in fields.items()}


def pixels(out_path, fields, paint, *, identity=(), sphere_halo=0, source_fields=None, paint_whole=None):
    # Registered rectangular stencils can supply native data at a different
    # resolution. Their signed fields travel with the output-aligned fields.
    if sphere_halo and source_fields is not None:
        raise ValueError("spherical and rectangular stencils are mutually exclusive")
    shape = next(iter(fields.values())).shape[:2]
    if (out_path is None or np.prod(shape) * 3 > MAX_BYTES
            or (sphere_halo and min(shape) < sphere_halo)
            or any(np.shape(value)[:2] != shape for value in fields.values())):
        if paint_whole is not None:
            return paint_whole()
        if source_fields is not None:
            area = (slice(0, shape[0]), slice(0, shape[1]))
            return paint({**fields, **source_fields(area)})
        return paint(fields)
    path = Path(out_path).parent / '.stage-cache' / 'raster-tiles' / (Path(out_path).name + '.npz')
    signature = fingerprint((renderer_identity(), np.__version__, identity, shape, TILE, sphere_halo))
    old = old_keys = old_digests = None
    count = ((shape[0] + TILE - 1) // TILE) * ((shape[1] + TILE - 1) // TILE)
    try:
        if path.stat().st_size <= MAX_BYTES + count * 1024:
            with np.load(path, allow_pickle=False) as saved:
                if str(saved['identity']) == signature:
                    candidate = saved['pixels']
                    keys, digests = saved['keys'], saved['digests']
                    if (candidate.shape == (*shape, 3) and candidate.dtype == np.uint8
                            and keys.shape == digests.shape == (count,)
                            and keys.dtype == digests.dtype == np.dtype('<U64')):
                        old, old_keys, old_digests = candidate, keys, digests
    except (OSError, ValueError, KeyError, EOFError, BadZipFile):
        pass
    cold = paint_whole() if old is None and paint_whole is not None else None
    # np.load returned a private array. Retain verified blocks in place.
    result = old if old is not None else np.empty((*shape, 3), dtype=np.uint8)
    keys, digests = [], []
    changed = False
    for top in range(0, shape[0], TILE):
        for left in range(0, shape[1], TILE):
            height, width = min(TILE, shape[0] - top), min(TILE, shape[1] - left)
            area = (slice(top, top + height), slice(left, left + width))
            block = (_sphere_block(fields, top, left, height, width, sphere_halo) if sphere_halo
                     else {name: value[area] for name, value in fields.items()})
            if source_fields is not None:
                block.update(source_fields(area))
            key = fingerprint(block)
            index = len(keys)
            keys.append(key)
            if (old is not None and old_keys[index] == key
                    and old_digests[index] == fingerprint((signature, key, result[area]))):
                digests.append(old_digests[index])
                continue
            painted = cold[area] if cold is not None else paint(block)
            if sphere_halo and cold is None:
                painted = painted[sphere_halo:sphere_halo + height, sphere_halo:sphere_halo + width]
            result[area] = painted
            changed = True
            digests.append(fingerprint((signature, key, result[area])))
    if not changed:
        return result
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.npz', delete=False) as handle:
            temporary = handle.name
            # Repeated colours and block keys compress well even at level 1.
            # Keep the same NumPy archive so older saves remain readable.
            with ZipFile(handle, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
                for name, value in (("identity", signature), ("pixels", result),
                                    ("keys", np.asarray(keys, dtype="<U64")),
                                    ("digests", np.asarray(digests, dtype="<U64"))):
                    with archive.open(name + ".npy", "w") as member:
                        np.lib.format.write_array(member, np.asanyarray(value), allow_pickle=False)
        replace_file(temporary, path)
    except OSError:
        pass
    finally:
        if temporary and os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return result
