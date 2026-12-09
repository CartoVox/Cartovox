"""Extract the 50 highest-discharge river systems for off-line course validation.

Reads the published RiverATLAS v1.0 shapefile ZIP (figshare file 20087486,
MD5 7a6d74226ce8fe6e7e0eb20e2abe71ee). The resulting reference stays on the
development machine. No application imports this tool. The native linework,
outlet coordinates and long-term outlet discharge are independent of ETOPO,
the Natural Earth linework used to build the world, and its model grid.
"""
import argparse
from pathlib import Path
import struct
import zipfile

import numpy as np


FIELDS = {"HYRIV_ID", "NEXT_DOWN", "MAIN_RIV", "ORD_CLAS", "DIS_AV_CMS"}


def dbf_batches(stream, wanted):
    """Read selected columns of a dBASE file in bounded batches."""
    header = stream.read(32)
    count, start, stride = struct.unpack_from("<IHH", header, 4)
    descriptors = stream.read(start - 32)
    columns = []
    offset = 1  # dBASE deletion flag
    for i in range(0, len(descriptors) - 1, 32):
        name = descriptors[i:i+11].split(b"\0")[0].decode("ascii")
        width = descriptors[i+16]
        if name in wanted:
            columns.append((name, f"S{width}", offset))
        offset += width
    names, formats, offsets = zip(*columns)
    dtype = np.dtype(dict(names=names, formats=formats, offsets=offsets, itemsize=stride))
    for begin in range(0, count, 8192):
        size = min(8192, count - begin)
        rows = np.frombuffer(stream.read(size * stride), dtype=dtype)
        yield begin, rows


def mainstems(stream):
    """Retain only main-stem reaches from the original regional tables."""
    kept = []
    for begin, rows in dbf_batches(stream, FIELDS):
        use = np.flatnonzero(rows["ORD_CLAS"].astype(int) == 1)
        items = np.zeros(len(use), dtype=[("row", "i4"), ("reach", "i4"), ("down", "i4"),
                                          ("basin", "i4"), ("discharge", "f8")])
        items["row"] = use + begin
        for target, source in (("reach", "HYRIV_ID"), ("down", "NEXT_DOWN"),
                               ("basin", "MAIN_RIV"), ("discharge", "DIS_AV_CMS")):
            items[target] = rows[source][use]
        kept.append(items)
    return np.concatenate(kept)


def extract(archive, output):
    tables = {}
    with zipfile.ZipFile(archive) as zipped:
        for name in zipped.namelist():
            if name.endswith(".dbf"):
                with zipped.open(name) as stream:
                    tables[name[:-4]] = mainstems(stream)
                print(name, flush=True)
        outlets = np.concatenate([rows[rows["down"] == 0] for rows in tables.values()])
        top = outlets[np.argsort(outlets["discharge"])[-50:][::-1]]
        ids, basins, next_reach, vertices = [], [], [], []
        for stem, rows in tables.items():
            selected = rows[np.isin(rows["basin"], top["reach"])]
            if not len(selected):
                continue
            index = np.frombuffer(zipped.read(stem + ".shx"), dtype=">i4", offset=100).reshape(-1, 2)
            with zipped.open(stem + ".shp") as stream:
                for row in selected:
                    offset, length = map(int, index[row["row"]])
                    stream.seek(offset * 2 + 8)
                    content = stream.read(length * 2)
                    kind = struct.unpack_from("<i", content)[0]
                    parts, count = struct.unpack_from("<ii", content, 36)
                    if kind != 3 or parts != 1:
                        raise ValueError(f"Unexpected main-stem geometry in reach {row['reach']}")
                    coords = np.frombuffer(content, dtype="<f8", count=count*2, offset=44+4*parts)
                    vertices.append(coords.reshape(-1, 2))
                    ids.append(row["reach"])
                    basins.append(row["basin"])
                    next_reach.append(row["down"])
    # A reach's end must meet its next reach's start. Confirm orientation
    # from real shared vertices; never infer the mouth from latitude or slope.
    by_id = {int(reach): i for i, reach in enumerate(ids)}
    for i, down in enumerate(next_reach):
        if down:
            following = vertices[by_id[int(down)]]
            if not np.allclose(vertices[i][-1], following[0], atol=1e-5, rtol=0):
                raise ValueError(f"Disconnected RiverATLAS reach {ids[i]} to {down}")
    np.savez_compressed(output, outlets=top, reach=ids, basin=basins, downstream=next_reach,
                        offsets=np.cumsum([0, *map(len, vertices)]), vertices=np.concatenate(vertices))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    extract(options.archive, options.output)
