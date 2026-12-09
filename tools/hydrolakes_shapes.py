"""Development-only reader for the original HydroLAKES v1 polygon archive."""
from pathlib import Path
import struct
import zipfile

import numpy as np

from tools.river_atlas_reference import dbf_batches

FILENAME = 'HydroLAKES_polys_v10_shp.zip'
URL = 'https://data.hydrosheds.org/file/hydrolakes/' + FILENAME


def lake_shapes(archive: Path, *, limit=None):
    fields = {"Hylak_id", "Lake_name", "Lake_area", "Elevation", "Pour_lat"}
    with zipfile.ZipFile(archive) as source:
        stem, = [name[:-4] for name in source.namelist() if name.lower().endswith(".dbf")]
        records = []
        with source.open(stem + ".dbf") as stream:
            for begin, rows in dbf_batches(stream, fields):
                area = rows["Lake_area"].astype(float)
                if limit:
                    selected = np.argsort(area)[-limit:]
                else:
                    # Below one sixteenth of a quarter-degree cell even a
                    # whole polygon cannot occupy one supersampled pixel.
                    latitude = np.radians(rows["Pour_lat"].astype(float))
                    selected = np.flatnonzero(area >= (27.8**2 / 16) * np.cos(latitude))
                for i in selected:
                    records.append((area[i], int(rows["Hylak_id"][i]), begin + int(i),
                                    rows["Lake_name"][i].decode("latin1").strip(),
                                    int(rows["Elevation"][i])))
                if limit:
                    records = sorted(records, reverse=True)[:limit]
        index = np.frombuffer(source.read(stem + ".shx"), dtype=">i4", offset=100).reshape(-1, 2)
        with source.open(stem + ".shp") as stream:
            for area, identifier, row, name, level in sorted(records, key=lambda item: item[2]):
                offset, length = map(int, index[row])
                stream.seek(offset*2 + 8)
                record = stream.read(length*2)
                if struct.unpack_from("<i", record)[0] != 5:
                    raise ValueError(f"Expected a polygon for HydroLAKES lake {identifier}")
                parts, count = struct.unpack_from("<ii", record, 36)
                starts = np.frombuffer(record, dtype="<i4", count=parts, offset=44)
                coords = np.frombuffer(record, dtype="<f8", count=count*2, offset=44+parts*4).reshape(-1, 2)
                yield area, identifier, name, level, np.split(coords, starts[1:])
