"""Portable, bounded restart points. Never deserialize executable objects."""
from __future__ import annotations

import base64
import hashlib
import json
import zlib

import numpy as np

ENGINE_ARRAYS = ("stock", "stores", "activity", "last_band")
LINK_ARRAYS = ("mode", "trail", "strength", "funded", "idle", "upgraded", "rail_years")
LIMIT = 64 << 20


def identity(engine):
    args = ["trade/3", engine.seed, engine.g.fingerprint, engine.params.as_dict(), engine.pins]
    return hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()


def capture(engine):
    state = engine.snapshot()
    state.update(identity=identity(engine), roles=engine.roles, created=sorted(engine.created.items()),
                 error=engine.worst_error, timeline=engine.timeline, yearly=engine.yearly,
                 parcels={k: getattr(engine, k).tolist() for k in ENGINE_ARRAYS},
                 links={k: getattr(engine.links, k).tolist() for k in LINK_ARRAYS},
                 life=engine.life.capture())
    raw = json.dumps(state, separators=(",", ":"), allow_nan=False, sort_keys=True).encode()
    if len(raw) > LIMIT:
        raise ValueError("Trade restart exceeds limit")
    return dict(year=engine.year, sha256=hashlib.sha256(raw).hexdigest(),
                state=base64.b64encode(zlib.compress(raw, 3)).decode("ascii"))


def restore(engine, point):
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(base64.b64decode(point["state"], validate=True), LIMIT)
        if not decoder.eof or decoder.unused_data or hashlib.sha256(raw).hexdigest() != point["sha256"]:
            raise ValueError("Damaged trade checkpoint")
        data = json.loads(raw)
        if data["identity"] != identity(engine) or data["year"] != point["year"]:
            raise ValueError("Trade checkpoint belongs to another run")
        engine.restore(data)
        for obj, key, names in ((engine, "parcels", ENGINE_ARRAYS), (engine.links, "links", LINK_ARRAYS)):
            for name in names:
                before = getattr(obj, name)
                array = np.asarray(data[key][name], dtype=before.dtype)
                if array.shape != before.shape or not np.isfinite(array).all():
                    raise ValueError("Trade checkpoint shape")
                setattr(obj, name, array)
        engine.life.restore(data["life"])
        engine.roles = data["roles"]
        engine.created = dict(data["created"])
        engine.worst_error = data["error"]
        engine.timeline = data["timeline"]
        engine.yearly = data["yearly"]
    except (KeyError, TypeError, zlib.error, OverflowError) as exc:
        raise ValueError("Damaged trade checkpoint") from exc
