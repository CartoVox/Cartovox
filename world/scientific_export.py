"""Portable numerical raster exports for GIS and scientific workflows.

The native ``world_data.npz`` remains the lossless source.  This module adds a
tool-neutral bundle: numeric GeoTIFF rasters, world files, a custom spherical
CRS, a data dictionary, provenance, and the original NPZ.  No lore notebooks,
author notes, revisions, or other personal project files are included.
"""

from __future__ import annotations

import json
import os
import tempfile
import zipfile
from typing import Any, Dict, Mapping

import numpy as np
from PIL import Image

from .manifest import read_json


SCHEMA_VERSION = 4

# Public, documented cell fields only.  Keeping this allowlist here makes the
# download's privacy boundary auditable and prevents later project files from
# being swept into the archive accidentally.
FIELD_METADATA: Dict[str, Dict[str, str]] = {
    "elevation": {"title": "Surface elevation", "units": "metres"},
    "land": {"title": "Land mask", "units": "boolean, 1 land"},
    "plate_id": {"title": "Tectonic plate identifier", "units": "category"},
    "boundary_type": {"title": "Plate boundary classification", "units": "category"},
    "boundary_intensity": {"title": "Normalized boundary intensity", "units": "0 to 1"},
    "plate_velocity_east": {"title": "Eastward plate motion", "units": "radians per million years"},
    "plate_velocity_north": {"title": "Northward plate motion", "units": "radians per million years"},
    "continental_crust": {"title": "Continental crust mask", "units": "boolean, 1 continental"},
    "temp_annual": {"title": "Mean annual temperature", "units": "degrees Celsius"},
    "temp_warmest": {"title": "Warmest seasonal temperature", "units": "degrees Celsius"},
    "temp_coldest": {"title": "Coldest seasonal temperature", "units": "degrees Celsius"},
    "precip_annual": {"title": "Annual precipitation", "units": "millimetres per year"},
    "drainage_km2": {"title": "Upstream drainage area", "units": "square kilometres"},
    "is_river": {"title": "Rendered river network", "units": "boolean, 1 river"},
    "lake": {"title": "Freshwater lake mask", "units": "boolean, 1 lake"},
    "salt_pan": {"title": "Endorheic salt-pan mask", "units": "boolean, 1 salt pan"},
    "tidal_range_m": {"title": "Equilibrium tidal range", "units": "metres"},
    "coastal_tidal_range_m": {"title": "Amplified coastal tidal range", "units": "metres"},
    "intertidal_fraction": {"title": "Intertidal cell fraction", "units": "0 to 1"},
    "ice_fraction": {"title": "Annual ice-cover fraction", "units": "0 to 1"},
    "biome_id": {"title": "Biome identifier", "units": "category"},
    "canopy": {"title": "Vegetation canopy fraction", "units": "0 to 1"},
    "aridity": {"title": "Aridity index", "units": "dimensionless"},
    "bedrock_id": {"title": "Bedrock parent-material class", "units": "category"},
    "soil_id": {"title": "Terrestrial soil class", "units": "category"},
    "soil_depth_m": {"title": "Estimated soil profile depth", "units": "metres"},
    "soil_fertility": {"title": "Relative soil fertility", "units": "0 to 1"},
    "soil_rockiness": {"title": "Surface rockiness", "units": "0 to 1"},
    "soil_drainage": {"title": "Free-drainage index", "units": "0 to 1"},
    "soil_organic_carbon": {"title": "Relative soil organic carbon", "units": "0 to 1"},
    "surface_crust_age_myr": {"title": "Estimated surface-parent crust age", "units": "million years"},
    "glacial_intensity": {"title": "Cold-phase glacial legacy", "units": "0 to 1"},
    "glacial_maximum_ice_thickness_m": {"title": "Maximum reconstructed ice thickness", "units": "metres"},
    "glacial_ice_flux": {"title": "Normalized palaeo-ice flux", "units": "0 to 1"},
    "glacial_erosion_m": {"title": "Glacial erosion depth", "units": "metres"},
    "glacial_deposition_m": {"title": "Glacial till deposition depth", "units": "metres"},
    "glacial_lake_potential": {"title": "Post-glacial lake potential", "units": "0 to 1"},
    "glacial_lake_density_per_10000_km2": {"title": "Estimated sub-grid glacial lake density", "units": "lakes per 10000 square kilometres"},
    "resource_primary_id": {"title": "Dominant geological resource province", "units": "category"},
    "resource_prospectivity": {"title": "Strongest geological prospectivity", "units": "0 to 1"},
    "resource_diversity": {"title": "Deposit families above prospectivity threshold", "units": "count"},
    "resource_development_potential": {"title": "Accessible resource-development potential", "units": "0 to 1"},
    "resource_hydrocarbons": {"title": "Hydrocarbon prospectivity", "units": "0 to 1"},
    "resource_coal": {"title": "Coal prospectivity", "units": "0 to 1"},
    "resource_iron": {"title": "Iron prospectivity", "units": "0 to 1"},
    "resource_copper": {"title": "Copper and base-metal prospectivity", "units": "0 to 1"},
    "resource_precious": {"title": "Precious-metal prospectivity", "units": "0 to 1"},
    "resource_evaporites": {"title": "Salt and evaporite prospectivity", "units": "0 to 1"},
    "resource_strategic": {"title": "Strategic-mineral prospectivity", "units": "0 to 1"},
    "resource_geothermal": {"title": "Geothermal prospectivity", "units": "0 to 1"},
    "suitability": {"title": "Settlement suitability", "units": "0 to 1"},
    "realm": {"title": "Realm assignment", "units": "category, negative is wilderness"},
    "fantasy_id": {"title": "Fantasy-region identifier", "units": "category"},
    "fantasy_intensity": {"title": "Fantasy influence intensity", "units": "0 to 1"},
    "geologic_terrane_id": {"title": "Deep-time terrane identifier", "units": "category"},
    "geologic_crust_age_myr": {"title": "Crust age", "units": "million years"},
    "geologic_crust_thickness_km": {"title": "Crust thickness", "units": "kilometres"},
}

_CATEGORICAL = {
    "plate_id", "boundary_type", "biome_id", "realm", "fantasy_id",
    "geologic_terrane_id", "bedrock_id", "soil_id",
    "resource_primary_id", "resource_diversity",
}
_BOOLEAN = {"land", "continental_crust", "is_river", "lake", "salt_pan"}
_METADATA_FILES = (
    "simulation_health.json", "tectonic_provenance.json",
    "orbital_forcing.json", "world_features.geojson",
)
_PRIVATE_CONFIG_FIELDS = {
    "out_dir", "terrain_heightmap_path", "geologic_foundation_path",
}


def _finite_summary(field: np.ndarray) -> Dict[str, Any]:
    if field.dtype == np.bool_:
        return {"true_cells": int(field.sum()), "false_cells": int((~field).sum())}
    finite = np.isfinite(field) if np.issubdtype(field.dtype, np.number) else None
    if finite is None or not finite.any():
        return {"finite_cells": 0}
    values = field[finite]
    return {
        "finite_cells": int(finite.sum()),
        "minimum": float(values.min()),
        "maximum": float(values.max()),
        "mean": float(values.mean()),
    }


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


def _save_numeric_tiff(path: str, name: str, field: np.ndarray) -> Dict[str, Any]:
    if name in _BOOLEAN:
        exported = np.asarray(field, dtype=np.uint8)
        mode = "L"
    elif name in _CATEGORICAL:
        exported = np.asarray(field, dtype=np.int32)
        mode = "I"
    else:
        exported = np.asarray(field, dtype=np.float32)
        mode = "F"
    Image.fromarray(exported, mode=mode).save(
        path, format="TIFF", compression="tiff_deflate")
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
    fields = {}
    for name, field in two_dimensional.items():
        if field.shape != (height, width):
            continue
        fields[name] = {
            **FIELD_METADATA[name],
            "source_dtype": str(field.dtype),
            "shape": [height, width],
            "summary": _finite_summary(field),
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
            "crs": "custom spherical geographic coordinates; see fantasy_planet.prj",
        },
        "fields": fields,
        "notes": [
            "GeoTIFF cell values are numerical data, not colour-mapped images.",
            "The accompanying TFW and PRJ files make the rasters directly placeable in GIS software.",
            "The custom sphere is not Earth and must not be silently assigned EPSG:4326.",
            "The original NPZ is included as the lossless native archive.",
        ],
    }


def export_scientific_bundle(world_dir: str) -> str:
    """Create an allowlisted scientific data zip and return its path."""
    world_dir = os.path.realpath(world_dir)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved numerical data")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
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
                dictionary = build_data_dictionary(archive, radius_km=radius_km)
                height = dictionary["grid"]["height"]
                width = dictionary["grid"]["width"]
                world_text = _world_file(width, height)
                prj_text = _crs_wkt(radius_km)
                for name, metadata in dictionary["fields"].items():
                    tiff_path = os.path.join(raster_dir, f"{name}.tif")
                    metadata.update(_save_numeric_tiff(
                        tiff_path, name, np.asarray(archive[name])))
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
                    "FANTASY MAP GENERATOR — SCIENTIFIC DATA\n\n"
                    "Open any rasters/*.tif in QGIS or another GIS package. "
                    "Keep its matching .tfw and .prj beside it. Values and "
                    "units are documented in data_dictionary.json. The NPZ "
                    "file is the lossless native dataset.\n")

            with zipfile.ZipFile(temporary_zip, "w", zipfile.ZIP_DEFLATED,
                                 compresslevel=6) as bundle:
                bundle.write(readme_path, "README.txt")
                bundle.write(dictionary_path, "data_dictionary.json")
                bundle.write(data_path, "native/world_data.npz")
                bundle.writestr(
                    "metadata/simulation_parameters.json",
                    json.dumps(public_parameters, indent=2,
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
                        ],
                    }, indent=2) + "\n")
                for filename in sorted(os.listdir(raster_dir)):
                    bundle.write(os.path.join(raster_dir, filename),
                                 f"rasters/{filename}")
                for filename in _METADATA_FILES:
                    source = os.path.join(world_dir, filename)
                    if os.path.isfile(source):
                        bundle.write(source, f"metadata/{filename}")
        os.replace(temporary_zip, output)
    except Exception:
        try:
            os.unlink(temporary_zip)
        except OSError:
            pass
        raise
    return output
