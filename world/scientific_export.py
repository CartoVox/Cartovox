"""Portable numerical raster exports for GIS and scientific workflows.

The native ``world_data.npz`` remains the lossless source.  This module adds a
tool-neutral bundle: numeric GeoTIFF rasters, world files, a custom spherical
CRS, a data dictionary, provenance, and the original NPZ.  No lore notebooks,
author notes, revisions, or other personal project files are included.
"""

from __future__ import annotations

import json
from collections import ChainMap
import os
import tempfile
import zipfile
from typing import Any, Dict, Mapping

import numpy as np
from PIL import Image

from .manifest import read_json
from .windows_safe import replace_file


SCHEMA_VERSION = 11

from .field_schema import (
    FIELD_METADATA, CATEGORICAL_FIELDS as _CATEGORICAL,
    BOOLEAN_FIELDS as _BOOLEAN,
)

# Storage and measurement are different contracts: an integer order/count can
# have a mean, but a category ID or receiver-cell index cannot.
_INDEX_FIELDS = frozenset({"flow_receiver_a", "flow_receiver_b", "channel_receiver"})
_LABEL_FIELDS = frozenset(name for name, metadata in FIELD_METADATA.items()
                          if metadata["units"].startswith("category")) | _INDEX_FIELDS

_METADATA_FILES = (
    "simulation_health.json", "tectonic_provenance.json",
    "orbital_forcing.json", "climate_coupling.json", "world_features.geojson", "hydrology_graph.json",
    "physiography.json", "aquifers.json", "domestication.json",
    "terrain_datum_migration.json",
)
_PRIVATE_CONFIG_FIELDS = {
    "out_dir", "terrain_heightmap_path", "geologic_foundation_path",
}


def _finite_summary(field: np.ndarray, weights: np.ndarray, *, name: str) -> Dict[str, Any]:
    from .measurements import area_mean
    scope = {"scope": "all finite raster cells; no land-only mask",
             "weighting": "spherical cell area (cosine of cell-centre latitude)"}
    if name in _BOOLEAN or field.dtype == np.bool_:
        truth = np.asarray(field, dtype=bool)
        return {**scope, "kind": "boolean", "true_cells": int(truth.sum()),
                "false_cells": int((~truth).sum()), "true_area_fraction": area_mean(truth, weights)}
    finite = np.isfinite(field) if np.issubdtype(field.dtype, np.number) else None
    if finite is None or not finite.any():
        return {**scope, "finite_cells": 0, "missing_cells": int(field.size), "mean": None}
    values = field[finite]
    summary = {
        **scope,
        "finite_cells": int(finite.sum()),
        "missing_cells": int(field.size - finite.sum()),
        "finite_area_fraction": area_mean(finite, weights),
        "minimum": float(values.min()),
        "maximum": float(values.max()),
    }
    if name in _LABEL_FIELDS:
        summary.update(kind="identifier", distinct_values=int(np.unique(values).size),
                       note="Identifiers, including any sentinel values, have no arithmetic mean.")
    elif name == "flow_angle_rad":
        summary.update(kind="bearing", note="Bearings wrap at a full turn; no linear mean is reported.")
    else:
        summary.update(kind="numerical", mean=area_mean(field, weights, finite))
    return summary


def _crs_wkt(radius_km: float) -> str:
    radius_m = float(radius_km) * 1000.0
    return (
        'GEOGCS["Fantasy Planet",DATUM["Fantasy_Sphere",'
        f'SPHEROID["Fantasy Sphere",{radius_m:.3f},0]],'
        'PRIMEM["Reference meridian",0],'
        'UNIT["degree",0.0174532925199433]]'
    )


def _world_file(width: int, height: int) -> str:
    dx = 360.0 / width
    dy = 180.0 / height
    return "\n".join((
        f"{dx:.12f}", "0.0", "0.0", f"{-dy:.12f}",
        f"{-180.0 + dx / 2.0:.12f}", f"{90.0 - dy / 2.0:.12f}", "",
    ))


def _georeference(width: int, height: int, radius_km: float):
    """The GeoTIFF tags that place a whole-globe raster on this planet.

    QGIS and GDAL read a TIFF's place and sphere from its own tags and not
    from a ``.prj`` beside it, so without these every raster opened with no
    coordinate system.
    """
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    from PIL.TiffTags import ASCII, DOUBLE, SHORT
    radius_m = float(radius_km) * 1000.0
    citation = "Fantasy Planet|"
    keys = ((1024, 0, 1, 2),                    # geographic, not projected
            (1025, 0, 1, 1),                    # a cell is an area
            (2048, 0, 1, 32767),                # its own system,
            (2049, 34737, len(citation), 0),    # by name
            (2050, 0, 1, 32767),
            (2054, 0, 1, 9102),                 # degrees
            (2056, 0, 1, 32767),
            (2057, 34736, 1, 0),                # on a sphere of this radius
            (2058, 34736, 1, 1))
    tags = ImageFileDirectory_v2()
    for tag, kind, values in (
            (33550, DOUBLE, (360.0 / width, 180.0 / height, 0.0)),
            (33922, DOUBLE, (0.0, 0.0, 0.0, -180.0, 90.0, 0.0)),
            (34735, SHORT, (1, 1, 0, len(keys), *(value for key in keys for value in key))),
            (34736, DOUBLE, (radius_m, radius_m)),
            (34737, ASCII, citation)):
        tags.tagtype[tag] = kind
        tags[tag] = values
    return tags


def _save_numeric_tiff(path: str, name: str, field: np.ndarray, radius_km: float) -> Dict[str, Any]:
    if name in _BOOLEAN:
        exported = np.asarray(field, dtype=np.uint8)
        mode = "L"
    elif name in _CATEGORICAL or name in _INDEX_FIELDS:
        if (not np.issubdtype(field.dtype, np.number) or np.iscomplexobj(field)
                or not np.isfinite(field).all() or not np.equal(field, np.floor(field)).all()):
            raise ValueError(f"{name} identifiers must be finite integers")
        if field.size and (np.min(field) < np.iinfo(np.int32).min or np.max(field) > np.iinfo(np.int32).max):
            raise ValueError(f"{name} identifiers exceed the supported TIFF integer range")
        exported = np.asarray(field, dtype=np.int32)
        mode = "I"
    else:
        exported = np.asarray(field, dtype=np.float32)
        mode = "F"
    Image.fromarray(exported, mode=mode).save(
        path, format="TIFF", compression="tiff_deflate",
        tiffinfo=_georeference(exported.shape[1], exported.shape[0], radius_km))
    return {"storage_dtype": str(exported.dtype), "tiff_mode": mode}


def build_data_dictionary(archive: Mapping[str, np.ndarray], *,
                          radius_km: float) -> Dict[str, Any]:
    two_dimensional = {
        name: np.asarray(archive[name]) for name in FIELD_METADATA
        if name in archive and np.asarray(archive[name]).ndim == 2
    }
    if not two_dimensional:
        raise ValueError("Saved world data has no supported two-dimensional fields")
    first = next(iter(two_dimensional.values()))
    height, width = first.shape
    if not height or not width or not np.isfinite(radius_km) or radius_km <= 0:
        raise ValueError("A nonempty raster and positive finite planet radius are required")
    latitude = np.deg2rad(90.0 - (np.arange(height) + .5) * (180.0 / height))
    # Only relative weights are needed. Avoid allocating Grid's full XYZ and
    # coordinate arrays for an exported metadata summary.
    weights = np.broadcast_to(np.cos(latitude)[:, None], (height, width))
    fields = {}
    for name, field in two_dimensional.items():
        if field.shape != (height, width):
            continue
        fields[name] = {
            **FIELD_METADATA[name],
            "source_dtype": str(field.dtype),
            "shape": [height, width],
            "summary": _finite_summary(field, weights, name=name),
            "raster": f"rasters/{name}.tif",
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "format": "equirectangular cell-centred numerical rasters",
        "grid": {
            "width": width,
            "height": height,
            "longitude_min_edge": -180.0,
            "longitude_max_edge": 180.0,
            "latitude_min_edge": -90.0,
            "latitude_max_edge": 90.0,
            "longitude_wraps": True,
            "row_order": "north to south",
            "planet_radius_km": float(radius_km),
            "crs": "custom spherical geographic coordinates, in each raster's own GeoTIFF tags and in its .prj",
        },
        "fields": fields,
        "notes": [
            "GeoTIFF cell values are numerical data, not colour-mapped images.",
            "Every raster carries its place and its sphere in its own GeoTIFF tags; the TFW and PRJ files beside it say the same for programs that read those.",
            "The custom sphere is not Earth and must not be silently assigned EPSG:4326.",
            "Generated category lookups and physical reports are under metadata/ when the saved world provides them.",
            "The original NPZ is included as the lossless native archive.",
            "Numerical means and boolean shares use spherical cell area, not pixel counts; each summary states its scope and missing coverage. Zero/sentinel values remain part of the stored domain.",
            "Category/cell identifiers and circular bearings have no arithmetic mean. Integer receiver indices retain integer TIFF storage.",
        ],
    }


def export_scientific_bundle(world_dir: str) -> str:
    """Create an allowlisted scientific data zip and return its path."""
    world_dir = os.path.realpath(world_dir)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical data")
    from .datum_migration_validation import read_public_record
    datum_migration = read_public_record(world_dir)
    config_path = os.path.join(world_dir, "world_config.json")
    if datum_migration is not None:
        # Historical translations do not authorize conflicting present settings.
        # Preserve legacy missing-datum scope; never guess a new current datum.
        from .datum_migration_validation import current_datum_recorded
        if os.path.isfile(config_path):
            with open(config_path, encoding='utf-8') as handle:
                config = json.load(handle)
        else:
            config = {}
        current_datum_recorded(config)
    else:
        config = read_json(config_path, {}) or {}
    radius_km = float(config.get("radius_km", 6100.0))
    public_parameters = {
        key: value for key, value in config.items()
        if key not in _PRIVATE_CONFIG_FIELDS and not key.endswith("_path")
    }

    output = os.path.join(world_dir, "scientific_data_bundle.zip")
    fd, temporary_zip = tempfile.mkstemp(
        prefix=".scientific-data-", suffix=".zip", dir=world_dir)
    os.close(fd)
    try:
        with tempfile.TemporaryDirectory(prefix="fantasymap-science-") as staging:
            raster_dir = os.path.join(staging, "rasters")
            os.makedirs(raster_dir)
            with np.load(data_path, allow_pickle=False) as archive:
                from .surface_liquid_validation import saved_check as saved_liquid_source_check
                liquid_source = saved_liquid_source_check(world_dir, archive)
                if liquid_source is not None and liquid_source.status == 'error':
                    raise ValueError(liquid_source.message)
                from .groundwater_validation import saved_check as saved_groundwater_source_check
                groundwater_source = saved_groundwater_source_check(world_dir, archive)
                if groundwater_source is not None and groundwater_source.status == 'error':
                    raise ValueError(groundwater_source.message)
                # Keep native arrays lazy; only effective geology needs an
                # overlay. Holding every native raster through TIFF export
                # would add another whole-world allocation on large grids.
                exported = ChainMap({}, archive)
                geology_metadata = None
                if {"land", "bedrock_id"}.issubset(archive.files):
                    from .lithology import effective, catalogue, FAMILIES, COVERS
                    geology, source, _ = effective(world_dir, archive)
                    exported.update(geology)
                    geology_metadata = catalogue(world_dir)
                    # Do not export private region names or author notes. The
                    # effective raster and authored mask carry the choices.
                    geology_metadata.pop('regions', None)
                    geology_metadata['rocks'] = [dict(value=i, **row) for i, row in enumerate(geology_metadata['rocks'])]
                    geology_metadata['families'] = [dict(value=i, name=name, code=code, color=color) for i,name,code,color in FAMILIES]
                    geology_metadata['covers'] = [dict(value=i, name=name) for i,name in enumerate(COVERS)]
                    geology_metadata.update(ice={"0": "No", "1": "Present ice"}, authored={"0": "Model candidate", "1": "Author region"})
                dictionary = build_data_dictionary(exported, radius_km=radius_km)
                height = dictionary["grid"]["height"]
                width = dictionary["grid"]["width"]
                world_text = _world_file(width, height)
                prj_text = _crs_wkt(radius_km)
                for name, metadata in dictionary["fields"].items():
                    tiff_path = os.path.join(raster_dir, f"{name}.tif")
                    metadata.update(_save_numeric_tiff(
                        tiff_path, name, np.asarray(exported[name]), radius_km))
                    with open(os.path.join(raster_dir, f"{name}.tfw"),
                              "w", encoding="ascii") as handle:
                        handle.write(world_text)
                    with open(os.path.join(raster_dir, f"{name}.prj"),
                              "w", encoding="ascii") as handle:
                        handle.write(prj_text + "\n")

            dictionary_path = os.path.join(staging, "data_dictionary.json")
            with open(dictionary_path, "w", encoding="utf-8") as handle:
                json.dump(dictionary, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            readme_path = os.path.join(staging, "README.txt")
            with open(readme_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "CARTOVOX: SCIENTIFIC DATA\n\n"
                    "Open any rasters/*.tif in QGIS or another GIS package: "
                    "each knows its place and this planet's size. The .tfw and "
                    ".prj beside it are for programs that read those. Values and "
                    "units are documented in data_dictionary.json. Category "
                    "lookups and physical reports are under metadata/. The "
                    "NPZ file is the lossless generated dataset. Named-rock TIFFs include author choices; metadata/geology.json describes their IDs and provenance.\n")

            with zipfile.ZipFile(temporary_zip, "w", zipfile.ZIP_DEFLATED,
                                 compresslevel=6) as bundle:
                bundle.write(readme_path, "README.txt")
                bundle.write(dictionary_path, "data_dictionary.json")
                bundle.write(data_path, "native/world_data.npz")
                if geology_metadata is not None:
                    bundle.writestr("metadata/geology.json", json.dumps(geology_metadata, indent=2) + "\n")
                bundle.writestr(
                    "metadata/simulation_parameters.json",
                    json.dumps(public_parameters, indent=2,
                               ensure_ascii=False) + "\n")
                # Anyone opening these rasters in a GIS deserves to know what
                # kind of planet they came from and which parts of it were
                # never simulated. Derived from the saved configuration, so an
                # older world carries it too.
                from .planet_classes import classify_planet
                bundle.writestr(
                    "metadata/planet_classification.json",
                    json.dumps(classify_planet(config), indent=2,
                               ensure_ascii=False) + "\n")
                bundle.writestr(
                    "metadata/export_manifest.json",
                    json.dumps({
                        "schema_version": SCHEMA_VERSION,
                        "privacy_boundary": (
                            "Only numerical fields, non-path simulation parameters, "
                            "physical provenance, health checks, and GIS features are included."),
                        "excluded": [
                            "author notes", "lore documents", "revisions",
                            "name choices", "source-file paths", "rendered images",
                            "datum migration edit IDs and private author-edit fingerprints",
                        ],
                    }, indent=2) + "\n")
                for filename in sorted(os.listdir(raster_dir)):
                    bundle.write(os.path.join(raster_dir, filename),
                                 f"rasters/{filename}")
                for filename in _METADATA_FILES:
                    source = os.path.join(world_dir, filename)
                    if filename == 'terrain_datum_migration.json':
                        if datum_migration is not None:
                            bundle.writestr(f'metadata/{filename}',
                                json.dumps(datum_migration, indent=2, allow_nan=False) + '\n')
                    elif os.path.isfile(source):
                        bundle.write(source, f"metadata/{filename}")
        replace_file(temporary_zip, output)
    except Exception:
        try:
            os.unlink(temporary_zip)
        except OSError:
            pass
        raise
    return output
