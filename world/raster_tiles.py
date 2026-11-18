"""Reuse exact geographic raster blocks before overlays and PNG encoding.

Callers supply completed shading and coast stencils, so a neighbour's edit
invalidates every affected block. Global vector overlays are drawn afterward.
The final PNG encoder still receives the same complete image in the same order.
"""
from pathlib import Path
import os
import tempfile
from zipfile import BadZipFile

import numpy as np

from .publication_reuse import fingerprint, renderer_identity
from .windows_safe import replace_file

TILE = 128
MAX_BYTES = 64 * 1024**2


def pixels(out_path, fields, paint, *, identity=()):
    shape = next(iter(fields.values())).shape[:2]
    if (out_path is None or np.prod(shape) * 3 > MAX_BYTES
            or any(np.shape(value)[:2] != shape for value in fields.values())):
        return paint(fields)
    path = Path(out_path).parent / '.stage-cache' / 'raster-tiles' / (Path(out_path).name + '.npz')
    signature = fingerprint((renderer_identity(), np.__version__, identity, shape, TILE))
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
    result = np.empty((*shape, 3), dtype=np.uint8)
    keys, digests = [], []
    changed = False
    for top in range(0, shape[0], TILE):
        for left in range(0, shape[1], TILE):
            area = (slice(top, top + TILE), slice(left, left + TILE))
            block = {name: value[area] for name, value in fields.items()}
            key = fingerprint(block)
            index = len(keys)
            if (old is not None and old_keys[index] == key
                    and old_digests[index] == fingerprint((signature, key, old[area]))):
                result[area] = old[area]
            else:
                result[area] = paint(block)
                changed = True
            keys.append(key)
            digests.append(fingerprint((signature, key, result[area])))
    if not changed:
        return result
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.npz', delete=False) as handle:
            temporary = handle.name
            # Uncompressed: already byte-sized pixels, cheap to read next time.
            np.savez(handle, identity=signature, pixels=result,
                     keys=np.asarray(keys, dtype='<U64'), digests=np.asarray(digests, dtype='<U64'))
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
