"""Project named Natural Earth features onto a region's own equal-area grid."""
from __future__ import annotations

import hashlib
import io
import json
from functools import lru_cache

import numpy as np

from .real_earth import _asset

# Natural Earth polygons, rivers and points share the packaged global label
# grid. RD30 adds kinds and more layers to the original six-layer bundle.
KINDS = {"ranges": "range", "deserts": "desert", "waters": "sea", "oceans": "ocean",
         "lakes": "lake", "rivers": "river", "continents": "continent", "islands": "island",
         "regions": "region", "peaks": "peak", "capes": "cape", "glaciers": "glacier"}
WATER = {"waters", "oceans", "lakes", "rivers"}


@lru_cache(maxsize=1)
def reference():
    source = _asset("earth-physical-names.npz")
    with np.load(io.BytesIO(source), allow_pickle=False) as data:
        names = json.loads(str(data["names"]))
        kinds = json.loads(str(data["kinds"])) if "kinds" in data else {}
        masks = {key: data[key] for key in names if key in KINDS and key in data.files}
    return names, kinds, masks, hashlib.sha256(source).hexdigest()


def location_features(ground, host_names, mode, source=None):
    """Terrain is labelled at its reference location. On simulated Earth
    the host must have identified the river, lake or desert and the fine
    ground must still carry it. Observed Earth uses all reference layers.
    Features clipped by a window get their label inside that window.
    """
    from .biomes import BIOME_INDEX, DESERT_CLASSES
    from .continent_features import interior_cell

    names, kinds, masks, _digest = source or reference()
    dry = np.isin(ground.world.get("biome_id"), [BIOME_INDEX[k] for k in DESERT_CLASSES])
    evidence = {"rivers": ground.river, "lakes": ground.lake, "deserts": dry & ground.dry}
    features = []
    for bucket, mask in masks.items():
        h, w = mask.shape
        rr = np.clip(((90 - ground.lat) * h / 180).astype(int), 0, h - 1)
        cc = (((ground.lon + 180) % 360) * w / 360).astype(int) % w
        ids = np.where(ground.inside, mask[rr, cc], 0)
        simulated = mode != "observed" and bucket in evidence
        matched = set((host_names.get(bucket) or {}).values()) if simulated else set()
        values, counts = np.unique(ids, return_counts=True)
        for label, count in zip(values, counts):
            if not label:
                continue
            name = names[bucket][label]
            if simulated and name not in matched:
                continue
            inside = ids == label
            if simulated:
                local = inside & evidence[bucket]
                if bucket == "rivers":
                    # A line in the reference spans several source pixels.
                    # Check its visible course in source pixels instead of
                    # requiring half a wide valley to be water at fine scale.
                    pixels = rr[inside] * w + cc[inside]
                    wet = rr[local] * w + cc[local]
                    if len(np.unique(wet)) < max(2, len(np.unique(pixels)) * .6):
                        continue
                elif local.sum() < count * .6:
                    continue
                inside = local
            cells = np.flatnonzero(inside)
            r, c = interior_cell(cells, inside.shape)
            kind = KINDS[bucket]
            if bucket in kinds:
                category = kinds[bucket][label]
                if category in ("bay", "strait", "sound", "plateau", "peninsula", "gorge", "valley"):
                    kind = category
            features.append({"id": f"earth-{bucket}-{label}", "kind": kind, "name": name,
                             "group": "water" if bucket in WATER else "land",
                             "at": ground.fraction(r, c), "latlon": list(ground.latlon(r, c)),
                             "cell": ground.finest_cell(r, c), "size_cells": len(cells)})
    features.sort(key=lambda row: (-row["size_cells"], row["id"]))
    for rank, row in enumerate(features, 1):
        row["rank"] = rank
    return features


def label_candidates(features, shape):
    """Point labels anchor at a cell inside the source feature, including
    water features on a clipped coast. All features stay searchable even
    when colliding labels give way to another name at a particular zoom."""
    from .continent_labels import STYLES, _candidate
    out = []
    for row in features:
        kind = row["kind"]
        _, size, upper, track, bold, italic, priority, zoom = STYLES.get(kind, STYLES["region"])
        style = {"kind": kind, "class": kind, "placement": "point", "size": size,
                 "upper": upper, "tracking": track, "bold": bold, "italic": italic,
                 "priority": priority, "zoom": zoom, "anchor": row["cell"], "extent_cells": 1,
                 "path": None, "feature": row["id"], "mark": False}
        name = row["name"].upper() if upper else row["name"]
        out.append(_candidate(row, name, style, shape=shape, count=len(features)))
    return out
