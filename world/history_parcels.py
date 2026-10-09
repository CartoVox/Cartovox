"""Lossless, bounded storage for native-resolution historical parcel labels.

The compressed array lives inside the immutable JSON snapshot, so its existing
digest also covers every cell. Older nested-list snapshots remain readable.
"""
from __future__ import annotations

import base64
import binascii
import zlib

import numpy as np

MAX_HISTORY_CELLS = 16_777_216
MAX_HISTORY_PARCELS = 250_000
ENCODING = "zlib-int32-le-v1"


def parcel_labels(value):
    if isinstance(value, dict):
        shape = value.get("shape")
        if (value.get("encoding") != ENCODING or not isinstance(shape, list) or len(shape) != 2
                or any(type(n) is not int or n <= 0 for n in shape)
                or shape[0] * shape[1] > MAX_HISTORY_CELLS):
            raise ValueError("The historical parcel grid is invalid")
        size = shape[0] * shape[1] * 4
        encoded = value.get("data")
        if not isinstance(encoded, str) or len(encoded) > 4 * (size + size // 100 + 1024) // 3 + 4:
            raise ValueError("The historical parcel encoding is invalid")
        try:
            compressed = base64.b64decode(encoded, validate=True)
            decoder = zlib.decompressobj()
            raw = decoder.decompress(compressed, size + 1)
        except (ValueError, binascii.Error, zlib.error) as exc:
            raise ValueError("The historical parcel encoding is damaged") from exc
        if len(raw) != size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            raise ValueError("The historical parcel encoding has the wrong size")
        labels = np.frombuffer(raw, dtype="<i4").reshape(shape)
    else:
        labels = np.asarray(value)
        if (labels.ndim != 2 or not labels.size or labels.size > MAX_HISTORY_CELLS
                or labels.dtype.kind not in "iu" or labels.min() < -1
                or labels.max() > np.iinfo(np.int32).max):
            raise ValueError("The historical parcel grid is invalid")
        labels = labels.astype(np.int32, copy=False)
    if labels.min() < -1:
        raise ValueError("The historical parcel grid is invalid")
    return labels


def encode_labels(value):
    labels = parcel_labels(value)
    return {"encoding": ENCODING, "shape": list(labels.shape),
            "data": base64.b64encode(zlib.compress(labels.astype("<i4", copy=False).tobytes())).decode("ascii")}
