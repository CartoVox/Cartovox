"""Project named Natural Earth features onto a region's own equal-area grid."""
from __future__ import annotations

import hashlib
import io
import json
from functools import lru_cache
from typing import NamedTuple

import numpy as np

from .real_earth import _asset

# Natural Earth polygons, rivers and points share the packaged global label
# grid. RD30 adds kinds and more layers to the original six-layer bundle.
KINDS = {"ranges": "range", "deserts": "desert", "waters": "sea", "oceans": "ocean",
         "lakes": "lake", "rivers": "river", "continents": "continent", "islands": "island",
         "regions": "region", "peaks": "peak", "capes": "cape", "glaciers": "glacier",
         "geography": "region", "sword": "river"}
WATER = {"waters", "oceans", "lakes", "rivers", "sword"}


class Reference(NamedTuple):
    names: dict
    kinds: dict
    masks: dict
    digest: str
    summits: tuple = ()
    lake_bits: np.ndarray | None = None


@lru_cache(maxsize=2)
def reference(mode="named"):
    source = _asset("earth-physical-names.npz")
    with np.load(io.BytesIO(source), allow_pickle=False) as data:
        names = json.loads(str(data["names"]))
        kinds = json.loads(str(data["kinds"])) if "kinds" in data else {}
        masks = {key: data[key] for key in names if key in KINDS and key in data.files}
    digest = hashlib.sha256(source).hexdigest()
    if mode != "observed":
        return Reference(names, kinds, masks, digest)
    # K5c's verified archive carries the surveyed lakes and named rivers
    # used for Observed Earth. Keep additional RD30 terrain layers.
    from .observed_earth import MANIFEST, open_bundle
    manifest = json.loads(_asset(MANIFEST))
    with open_bundle() as data:
        surveyed = json.loads(str(data["feature_names"]))
        for key, labels in surveyed.items():
            if key in KINDS and key in data:
                masks[key] = data[key]
                # The two bundles number the same names independently.
                by_name = dict(zip(names.get(key, ()), kinds.get(key, ())))
                kinds[key] = [by_name.get(label) for label in labels]
                names[key] = labels
        if "lake_shore_id" in data and "lake_sixteenths" in data:
            shore = data["lake_shore_id"]
            masks["lakes"] = np.where((masks["lakes"] == 0) & (data["lake_sixteenths"] > 0),
                                      shore, masks["lakes"])
        lake_bits = data["lake_subcells"] if "lake_subcells" in data else None
        if lake_bits is not None:
            masks["lakes"] = data["lake_shore_id"]
        if "sword_labels" in data and "sword_names" in data:
            masks["sword"] = data["sword_labels"]
            names["sword"] = json.loads(str(data["sword_names"]))
        summits = tuple(json.loads(str(data["summits"]))) if "summits" in data else ()
        if summits:
            masks.pop("peaks", None)
    return Reference(names, kinds, masks, digest + manifest["bundle"]["sha256"], summits, lake_bits)


def _small_lake_site(ground, bits, pixels):
    """A lake can be smaller than one regional working cell. Locate a
    surveyed wet subcell in the window and retain its actual coordinates."""
    _, h, w = bits.shape
    for pixel in np.unique(pixels):
        row, col = divmod(int(pixel), w)
        for block, word in enumerate(bits[:, row, col]):
            word = int(word)
            while word:
                first = word & -word
                y, x = divmod(block * 64 + first.bit_length() - 1, 16)
                lat = 90 - (row + (y + .5) / 16) * 180 / h
                lon = (col + (x + .5) / 16) * 360 / w - 180
                cell = ground.cell_of(lat, lon)
                if cell is not None and ground.inside[cell]:
                    return cell, [lat, lon]
                word ^= first
    return None


def location_features(ground, host_names, mode, source=None):
    """Terrain is labelled at its reference location. On simulated Earth
    the host must have identified the river, lake or desert and the fine
    ground must still carry it. Observed Earth uses all reference layers.
    Features clipped by a window get their label inside that window.
    """
    from .biomes import BIOME_INDEX, DESERT_CLASSES
    from .continent_features import interior_cell

    source = source or reference(mode)
    names, kinds, masks = source.names, source.kinds, source.masks
    evidence = {}
    if mode != "observed":
        host_desert = np.isin(ground.world.get("biome_id"), [BIOME_INDEX[k] for k in DESERT_CLASSES])
        # Regional rainfall can carve a wet pocket in a desert on the globe.
        # Use the regional climate solver's desert threshold at the label.
        evidence = {"rivers": ground.river, "lakes": ground.lake,
                    "deserts": host_desert & ground.dry & (ground.fields["aridity"] < 0.5)}
    features = []
    credits = {"sword": "SWOT River Database (SWORD)"}
    if mode == "observed":
        credits["lakes"] = "HydroLAKES / Natural Earth"
    land_names, river_names = set(), set()
    # Prefer the specific survey over its general geographical polygon or
    # an additional river-reach label for the same name in this window.
    for bucket in sorted(masks, key=lambda key: key in ("geography", "sword")):
        mask = masks[bucket]
        h, w = mask.shape
        rr = np.clip(((90 - ground.lat) * h / 180).astype(int), 0, h - 1)
        cc = (((ground.lon + 180) % 360) * w / 360).astype(int) % w
        ids = np.where(ground.inside, mask[rr, cc], 0)
        shoreline = None
        if bucket == "lakes" and source.lake_bits is not None:
            from .observed_earth import sample_shoreline
            shoreline = sample_shoreline(source.lake_bits, (ground.lon + 180) * w / 360 - .5,
                                         (90 - ground.lat) * h / 180 - .5)
        simulated = bucket in evidence
        matched = set((host_names.get(bucket) or {}).values()) if simulated else set()
        nonzero = np.flatnonzero(ids)
        if not nonzero.size:
            continue
        labeled = nonzero[np.argsort(ids.flat[nonzero], kind="stable")]
        boundaries = np.flatnonzero(np.diff(ids.flat[labeled])) + 1
        for cells in np.split(labeled, boundaries):
            label = int(ids.flat[cells[0]])
            name = names[bucket][label]
            if not name or simulated and name not in matched:
                continue
            if (bucket == "geography" and name in land_names) or (bucket == "sword" and name in river_names):
                continue
            if simulated:
                local = cells[evidence[bucket].flat[cells]]
                if bucket == "rivers":
                    # Compare the visible course in source pixels; only the
                    # channel, not the whole coarse valley, needs to be wet.
                    pixels = rr.flat[cells] * w + cc.flat[cells]
                    wet = rr.flat[local] * w + cc.flat[local]
                    if len(np.unique(wet)) < max(2, len(np.unique(pixels)) * .6):
                        continue
                elif len(local) < len(cells) * .6:
                    continue
                cells = local
            site = None
            if shoreline is not None:
                wet = cells[shoreline.flat[cells]]
                if not len(wet):
                    site = _small_lake_site(ground, source.lake_bits, rr.flat[cells] * w + cc.flat[cells])
                    if site is None:
                        continue
                cells = wet
            if site is None:
                r, c = interior_cell(cells, ids.shape)
                coordinates = list(ground.latlon(r, c))
            else:
                (r, c), coordinates = site
            if bucket not in WATER:
                land_names.add(name)
            elif KINDS[bucket] == "river":
                river_names.add(name)
            kind = KINDS[bucket]
            if bucket in kinds:
                category = kinds[bucket][label]
                if category in ("bay", "strait", "sound", "plateau", "peninsula", "gorge", "valley"):
                    kind = category
            features.append({"id": f"earth-{bucket}-{label}", "kind": kind, "name": name,
                             "source": credits.get(bucket, "Natural Earth"),
                             "group": "water" if bucket in WATER else "land",
                             "at": ground.fraction(r, c), "latlon": coordinates,
                             "cell": ground.finest_cell(r, c), "size_cells": max(1, len(cells))})
    for index, (lon, lat, name, *metadata) in enumerate(source.summits):
        cell = ground.cell_of(lat, lon)
        if cell is None or not ground.inside[cell] or not name:
            continue
        features.append({"id": f"earth-summit-{index}", "kind": "peak", "name": name,
                         "group": "land", "source": "Natural Earth", "at": ground.fraction(*cell),
                         "latlon": [lat, lon], "cell": ground.finest_cell(*cell), "size_cells": 1,
                         **({"height_m": metadata[0]} if metadata and metadata[0] is not None else {})})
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
