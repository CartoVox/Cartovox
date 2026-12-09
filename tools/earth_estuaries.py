"""Locate surveyed channel crossings of the marine coast at both Earth resolutions.

SWBD distinguishes rivers and lakes from marine water (FACC BA040). Use its
one-degree source tiles on large low-lying reaches, and Natural Earth's land
outline on coastal reaches worldwide, including the Arctic outside SRTM.
Only samples on a surveyed centreline can move a river's receiving boundary.
"""

from functools import lru_cache
import json
import math
import re
import sqlite3
import struct
import zipfile

import cv2
import numpy as np

from tools.sword_channels import points

SWBD = "https://srtm.kurviger.de/SWBD/"
LAND = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_land.geojson"


def ocean_mask(path):
    """Rasterize marine multipart polygons and holes in one SWBD source tile."""
    name = path.name
    x = int(name[1:4]) * (-1 if name[0] == "w" else 1)
    y = int(name[5:7]) * (-1 if name[4] == "s" else 1)
    with zipfile.ZipFile(path) as archive:

        def member(ext):
            return archive.read(next(n for n in archive.namelist() if n.lower().endswith(ext)))

        db = member(".dbf")
        start, stride = struct.unpack_from("<HH", db, 8)
        size = struct.unpack_from("<I", db, 4)[0]
        rows = np.ndarray((size,), dtype="S5", buffer=db, offset=start + 1, strides=(stride,))
        marine = np.flatnonzero(rows == b"BA040")
        if not marine.size:
            return None
        shapes = member(".shp")
        index = np.frombuffer(member(".shx"), ">i4", offset=100).reshape(-1, 2)
        mask = np.zeros((512, 512), np.uint8)
        for k in marine:
            off = int(index[k, 0]) * 2 + 8
            parts, count = struct.unpack_from("<ii", shapes, off + 36)
            starts = np.frombuffer(shapes, "<i4", count=parts, offset=off + 44)
            xy = np.frombuffer(shapes, "<f8", count=count * 2, offset=off + 44 + parts * 4).reshape(-1, 2)
            pix = np.rint(((xy - [x, y + 1]) * [512, -512] - 0.5) * 16).astype(np.int32)
            cv2.fillPoly(mask, np.split(pix, starts[1:]), 1, shift=4)
        return mask


def land_mask(path, h):
    mask = np.zeros((h, 2 * h), np.uint8)
    for feature in json.loads(path.read_text())["features"]:
        g = feature["geometry"]
        for polygon in g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]:
            rings = [
                np.rint(((np.array(r)[:, :2] - [-180, 90]) * [h / 180, -h / 180] - 0.5) * 16).astype(
                    np.int32
                )
                for r in polygon
            ]
            cv2.fillPoly(mask, rings, 1, shift=4)
    return mask


class Coast:
    def __init__(self, raw, download, height):
        self.raw, self.download = raw / "swbd", download
        self.tiles = {}
        for sign in ("east", "west"):
            stem = "SWBD" + sign + "/"
            index = download(SWBD + stem + "index.html", self.raw / (sign + ".html"))
            for name in re.findall(r'href="([ew]\d{3}[ns]\d\d[a-z]\.zip)"', index.read_text()):
                self.tiles[name[:7]] = stem + name
        self.land = land_mask(download(LAND, raw / "ne_10m_land.geojson"), height * 8)
        self.heights = [height, height // 2]
        self.counts = {h: np.zeros((2, 2, h, 2 * h), np.uint32) for h in self.heights}

    @lru_cache(maxsize=12)
    def tile(self, x, y):
        code = f"{'e' if x >= 0 else 'w'}{abs(x):03}{'n' if y >= 0 else 's'}{abs(y):02}"
        if code not in self.tiles:
            return False, None
        ref = self.tiles[code]
        return True, ocean_mask(self.download(SWBD + ref, self.raw / ref.split("/")[-1]))

    def sample(self, path):
        with sqlite3.connect(path) as db:
            for geom, area, elev, distance in db.execute(
                "select geom,facc,wse,dist_out from reaches where facc>=10000 "
                "and (wse<20 or wse is null) and dist_out<500000 order by cast(x as int), cast(y as int)"
            ):
                xy = points(geom)[::8]
                h = self.land.shape[0]
                r = np.clip(((90 - xy[:, 1]) * h / 180).astype(int), 0, h - 1)
                c = ((180 + xy[:, 0]) * h / 180).astype(int) % (2 * h)
                for tier, counts in self.counts.items():
                    idx = r // (h // tier), c // (h // tier)
                    np.add.at(counts[0, 0], idx, 1)
                    np.add.at(counts[0, 1], idx, 1 - self.land[r, c])
                if area < 50000 or elev is None or elev >= 10 or distance >= 450000:
                    continue
                tiles = np.floor(xy).astype(int)
                for x, y in set(map(tuple, tiles)):
                    present, mask = self.tile(x, y)
                    if not present:
                        continue
                    use = (tiles[:, 0] == x) & (tiles[:, 1] == y)
                    sel = xy[use]
                    marine = (
                        0
                        if mask is None
                        else mask[
                            np.clip(((y + 1 - sel[:, 1]) * 512).astype(int), 0, 511),
                            np.clip(((sel[:, 0] - x) * 512).astype(int), 0, 511),
                        ]
                    )
                    for tier, counts in self.counts.items():
                        idx = r[use] // (h // tier), c[use] // (h // tier)
                        np.add.at(counts[1, 0], idx, 1)
                        np.add.at(counts[1, 1], idx, marine)

    def finish(self):
        return {
            ("" if i == 0 else "quick_") + "marine_channel": (
                (self.counts[h][:, 1] > 0) & (2 * self.counts[h][:, 1] >= self.counts[h][:, 0])
            ).any(axis=0)
            for i, h in enumerate(self.heights)
        }
