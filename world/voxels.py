"""Bounded, read-only voxel samples from a committed simulation.

Samples are source-cell values, never interpolated categorical fields or
invented terrain detail. Regional windows wrap longitude across the dateline.
The browser builds continuous landscapes, relief planets or exposed voxel faces.

The sample travels as one binary body (``encode``): a JSON header followed by
packed typed arrays. Two million cells are 40 MB this way; the same sample as
JSON text was 149 MB and took the browser seconds to parse.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np

from .biomes import BIOME_COLORS, BIOME_INDEX, BIOME_NAMES
from .custom_biomes import listed
from .manifest import load_manifest


MAX_DETAIL = 2048
MAX_SAMPLES = 2_097_152
FIELDS = ("elevation", "biome_id", "is_river", "lake", "realm",
          "temp_annual", "precip_annual")
#: Transport dtype per field. Elevation keeps millimetres at 10 km in
#: float32; classes and masks are exact integers.
#: The Satellite look's ground colour (world/satellite.py native_inputs:
#: biome tone, canopy, rock, desert and snow), one sRGB byte per channel.
#: A picture of the saved fields, not a field of its own, so the 3D view's
#: Natural terrain shows the ground the Satellite look shows.
COLOUR_FIELDS = ("natural_r", "natural_g", "natural_b")
DTYPES = {"elevation": np.float32, "temp_annual": np.float32,
          "precip_annual": np.float32, "biome_id": np.uint8, "realm": np.int32,
          "lake": np.uint8, "is_river": np.uint8,
          "natural_r": np.uint8, "natural_g": np.uint8, "natural_b": np.uint8,
          "outside": np.uint8}
MAGIC = b"ATLASVOX"
CONTENT_TYPE = "application/vnd.atlas.voxel-sample"


def _stamp(path: Path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _flat_summary(world_dir: Path) -> dict | None:
    """A flat world's saved grid and edge, or None for a globe
    or a disc. A ring system's sheet folders carry their own."""
    path = world_dir / "flat_world.json"
    if not path.is_file():
        return None
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return summary if isinstance(summary, dict) else {}


def voxel_data(world_dir: str, *, detail: int = 160,
               lat: float = 0, lon: float = 0,
               span: float | None = None,
               identity_dir: str | None = None, face: str = "front") -> dict:
    """Return at most MAX_SAMPLES cells, with a longest edge of MAX_DETAIL.

    ``identity_dir`` names the saved world whose id and revision the sample
    belongs to when the terrain is read from a ring system's sheet folder
    (``rings/<ring_id>/``) rather than the world's root. A disc's sample is
    its own round map, the ``face`` named (world/disc_terrain.py).
    """
    if isinstance(detail, bool) or int(detail) != detail or not 32 <= detail <= MAX_DETAIL:
        raise ValueError("detail must be an integer between 32 and 2048")
    if not math.isfinite(lat) or not -90 <= lat <= 90:
        raise ValueError("lat must be between -90 and 90")
    if not math.isfinite(lon) or not -180 <= lon <= 180:
        raise ValueError("lon must be between -180 and 180")
    if span is not None and (not math.isfinite(span) or not 5 <= span <= 180):
        raise ValueError("span must be between 5 and 180 degrees")
    path = Path(world_dir) / "world_data.npz"
    if not path.is_file():
        raise FileNotFoundError("Generate a full world to view its saved terrain as voxels.")
    from .disc_worlds import disc_of
    disc = disc_of(str(world_dir))
    if disc is not None and identity_dir is None:
        from .disc_terrain import sample
        return sample(str(world_dir), disc, detail=int(detail), face=face, lat=lat, lon=lon, span=span)
    identity = Path(identity_dir) if identity_dir is not None else Path(world_dir)
    sheet = _flat_summary(Path(world_dir))
    flat = sheet is not None
    before = _stamp(path)
    revision = (load_manifest(str(identity)) or {}).get("active_revision")
    with np.load(path, allow_pickle=False) as saved:
        missing = set(FIELDS) - set(saved.files)
        if missing:
            raise ValueError("This world lacks voxel source fields. Generate or re-simulate a full world.")
        elevation = saved["elevation"]
        if elevation.ndim != 2 or min(elevation.shape) < 2:
            raise ValueError("The saved elevation grid must be two-dimensional.")
        height, width = elevation.shape
        if span is None:
            r0, r1, c0, c1 = 0, height, 0, width
        else:
            north, south = min(90, lat + span / 2), max(-90, lat - span / 2)
            r0 = max(0, int(math.floor((90 - north) / 180 * height)))
            r1 = min(height, max(r0 + 1, int(math.ceil((90 - south) / 180 * height))))
            c0 = int(math.floor((lon - span / 2 + 180) / 360 * width))
            c1 = max(c0 + 1, int(math.ceil((lon + span / 2 + 180) / 360 * width)))
        rows, columns = r1 - r0, c1 - c0
        ratio = min(1.0, detail / max(rows, columns), math.sqrt(MAX_SAMPLES / (rows * columns)))
        # Flooring keeps square/regional windows inside the total sample budget.
        out_h = max(1, min(detail, math.floor(rows * ratio + 1e-9)))
        out_w = max(1, min(detail, math.floor(columns * ratio + 1e-9)))
        ri = r0 + np.floor((np.arange(out_h) + .5) * rows / out_h).astype(int)
        ci = (c0 + np.floor((np.arange(out_w) + .5) * columns / out_w).astype(int)) % width
        fields = {}
        for name in FIELDS:
            field = elevation if name == "elevation" else saved[name]
            if field.shape != (height, width) or field.dtype.kind not in "biuf":
                raise ValueError(f"Invalid saved voxel field: {name}")
            sample = field[np.ix_(ri, ci)]
            if flat and name == "biome_id":
                # A flat world saves open water as -1; the palette's ocean is
                # the same ground and is what every reader of a sample lists.
                sample = np.where(sample < 0, BIOME_INDEX["ocean"], sample)
            if not np.isfinite(sample).all():
                raise ValueError(f"Non-finite saved voxel field: {name}")
            if name in ("biome_id", "realm"):
                if not np.equal(sample, np.floor(sample)).all():
                    raise ValueError(f"Invalid categorical voxel field: {name}")
                lower, upper = (0, len(BIOME_NAMES) - 1) if name == "biome_id" else (-1, 2**31 - 1)
                if np.any(sample < lower) or np.any(sample > upper):
                    raise ValueError(f"Invalid saved {name} identifiers")
            elif name in ("lake", "is_river"):
                if not np.isin(sample, [0, 1]).all():
                    raise ValueError(f"Invalid saved water mask: {name}")
            elif np.any(np.abs(sample) > 1e9):
                raise ValueError(f"Saved voxel field out of range: {name}")
            fields[name] = np.ascontiguousarray(sample.ravel(), dtype=DTYPES[name])
    fields.update(_natural_colour(world_dir, ri, ci))
    if _stamp(path) != before or (load_manifest(str(identity)) or {}).get("active_revision") != revision:
        raise RuntimeError("The world changed while loading terrain. Try again.")
    sample = {
        "schema_version": 1,
        "world_id": identity.name,
        "active_revision": revision,
        "width": out_w, "height": out_h,
        "source_width": width, "source_height": height,
        "window_width": columns, "window_height": rows,
        "requested_detail": detail, "sample_limit": MAX_SAMPLES,
        "source_rows": ri.tolist(), "source_columns": ci.tolist(),
        "bounds": {"north": 90 - r0 / height * 180,
                   "south": 90 - r1 / height * 180,
                   "west": c0 / width * 360 - 180,
                   "east": c1 / width * 360 - 180},
        "fields": fields,
        "biomes": [{"id": i, "name": name, "color": BIOME_COLORS[i].tolist()}
                   for i, name in enumerate(BIOME_NAMES) if listed(i)],
        "sampling": "Source-cell samples; small features can be omitted at lower detail. Regional views reveal available saved detail.",
    }
    if flat:
        # The browser hides the globe view on these worlds and can wrap the
        # east-west seam of a ring or a doughnut.
        sample["shape"] = "flat"
        sample["edge"] = str(sheet.get("edge") or "")
        if sample["edge"] == "ring":
            grid = sheet.get("grid")
            cell_km = grid.get("cell_km") if isinstance(grid, dict) else None
            if isinstance(cell_km, (int, float)) and math.isfinite(cell_km) and cell_km > 0:
                sample["horizontal_span_km"] = max(columns, rows) * cell_km
    return sample



def _natural_colour(world_dir, rows, columns) -> dict:
    """The Satellite look's ground colour at the sampled cells, or nothing
    when the saved world cannot give it (the browser then falls back to its
    own biome palette)."""
    from .satellite import native_inputs
    try:
        albedo = native_inputs(world_dir)["albedo"]
    except (OSError, ValueError, KeyError):
        return {}
    sample = np.clip(np.rint(albedo[np.ix_(rows, columns)]), 0, 255).astype(np.uint8)
    return {name: np.ascontiguousarray(sample[..., channel].ravel())
            for channel, name in enumerate(COLOUR_FIELDS)}


def _carried(data: dict) -> tuple:
    """The fields a sample carries: every source field, the ground colour
    when it has one, and a disc's cells past its rim (world/disc_terrain.py)."""
    return FIELDS + tuple(name for name in (*COLOUR_FIELDS, "outside") if name in data["fields"])


def encode(data: dict) -> bytes:
    """Pack a sample as ``MAGIC``, a 4-byte header length, the JSON header and
    the field arrays in header order, each 4-byte aligned.

    The header is the sample without ``fields``, plus an ``encoding`` entry
    that names every array's dtype, byte offset (from the end of the header)
    and count, so a reader never guesses the layout. Field values may arrive
    as lists (tests and fixtures); they are cast to the transport dtypes
    exactly as ``voxel_data`` does.
    """
    carried = _carried(data)
    arrays = {name: np.ascontiguousarray(np.asarray(data["fields"][name]).ravel(), dtype=DTYPES[name])
              for name in carried}
    count = data["width"] * data["height"]
    if any(array.size != count for array in arrays.values()):
        raise ValueError("Voxel fields must match the sample grid")
    header = {key: value for key, value in data.items() if key != "fields"}
    layout, offset = [], 0
    for name in carried:
        layout.append({"name": name, "dtype": arrays[name].dtype.name, "offset": offset, "count": count})
        offset += (arrays[name].nbytes + 3) // 4 * 4
    header["encoding"] = {"format": "cartovox-voxel-sample", "version": 1, "layout": layout}
    text = json.dumps(header, allow_nan=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    body = bytearray(MAGIC + struct.pack("<I", len(text)) + text)
    for name in carried:
        body += arrays[name].tobytes()
        body += b"\0" * (-arrays[name].nbytes % 4)
    return bytes(body)


def decode(body: bytes) -> dict:
    """The inverse of ``encode``; the browser has the same reader in JS."""
    if not isinstance(body, (bytes, bytearray)) or body[:len(MAGIC)] != MAGIC or len(body) < len(MAGIC) + 4:
        raise ValueError("Not a voxel sample")
    (length,) = struct.unpack_from("<I", body, len(MAGIC))
    start = len(MAGIC) + 4
    header = json.loads(bytes(body[start:start + length]).decode("utf-8"))
    encoding = header.pop("encoding")
    if encoding.get("format") != "cartovox-voxel-sample" or encoding.get("version") != 1:
        raise ValueError("Unsupported voxel sample encoding")
    fields = {}
    for entry in encoding["layout"]:
        dtype = np.dtype(entry["dtype"])
        offset = start + length + entry["offset"]
        if offset % 4 or offset + entry["count"] * dtype.itemsize > len(body):
            raise ValueError("Truncated voxel sample")
        fields[entry["name"]] = np.frombuffer(body, dtype=dtype, count=entry["count"], offset=offset)
    return {**header, "fields": fields}
