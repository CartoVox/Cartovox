"""A rebuild that changes only the story resumes after the simulation.

A story pin enters the rebuild after settlements are decided
(:mod:`world.edit_plan`), and so do renamed places, edited lore and drawn
realms' reports. Rebuilding for one of those used to run tectonics, climate,
hydrology and everything else again, which is most of a world's build time and
changes nothing they depend on. This module saves what the rebuild's second
half needs from its first, so the next rebuild whose simulation inputs are
unchanged starts at the names.

**What is saved.** At the end of a full rebuild, ``.stage-cache/`` in the
world folder holds the simulated world as :func:`world.override._publish_world`
receives it: the stage objects cut down to what that function reads (the
``READ`` lists, measured by recording every attribute it touched on worlds
with atlas plates, fantasy switched off, drawn regions and realms), the small
reports measured beside the simulation, and the arrays. An array already in
``world_data.npz`` is read from there instead of being stored twice; the rest
are stored compactly. A dropped attribute is not silently absent: reading it
raises :class:`CheckpointMiss` (a ``BaseException``, so no ``except
Exception`` in the maps or lore can swallow it), and the rebuild starts again
from tectonics.

**Precision.** The archive keeps most float fields as float32. Exact drainage
height differences remain float64, as in the numerical archive. The second half of
every rebuild, resumed or not, reads the float fields it uses at that
precision, rounded in place when the simulation ends, so a resumed rebuild and
a full one draw the same maps and write the same numbers. It is also what any
later redraw from the archive sees.

**When it is used.** Only when everything the simulation reads is what it
was: the code, the seed, the resolved settings, every edit but the story pins,
the preserved terrain, the climate zones of the world brief (the only part
of it the simulation reads once a world is built), the realm roster and the
generated nations' claims on ground (lore_overrides ``realm_powers``), the
import recipe, the files the settings point at (a deep-time foundation, a
tectonic intent, an imported heightfield), and the parts of the world's last
output the simulation reads back — where each town stood (for their numbers)
and the seam of the map. The saved key is taken when the rebuild that wrote the
checkpoint finished, and only after checking that reading those outputs back
would lead to the same simulation (:func:`_fixed_point`); otherwise nothing is
saved and the next rebuild runs in full. The files that describe only the
simulation (the archive, the physical data maps, their provenance) are not
rewritten by a resumed rebuild, so their sizes and times are part of the
check too.

**Code identity.** Source checkouts bind the reached Python dependencies at
the terrain or simulation boundary. Opaque imports fall back to the complete
code snapshot. Publication still binds the complete snapshot, and installed
builds keep the executable or ground epoch policy below. Runtime versions and native transport
selection/bytes are bound too; mutable backend changes are checked on each
use. Experimental Metal's float32 kernels are chosen by local precision/speed
checks rather than bitwise CPU equivalence, so the processor is part of every
key: Metal results are reused by Metal rebuilds, never by CPU ones.
Old opaque identities are never translated into compatible byte keys.

The saved ground of an installed build is the one exception
(:func:`_ground_code_fingerprint`). Every update changes the executable, so
binding its bytes refused every local rebuild after every update until one
whole rebuild, whether or not the update touched the ground. An installed
build binds the ground's generator epoch instead (world/build_stamp.py
``ground_epoch``): the project bumps the epoch whenever the same seed and
settings stop making the same ground, and an epoch counts as the ground's
unless it is listed as one that left the ground alone, so a forgotten listing
costs a whole rebuild, never a stale one. A source checkout, where ground code
changes between commits without an epoch, keeps the byte identity. Everything
else an installed build keeps (this checkpoint, name drafts, river courses,
sea lanes, plates, publication reuse) binds the story epoch the same way
(world/build_stamp.py ``story_epoch``): a patch keeps it unless it says
otherwise, a generator epoch or a new release line never does.

**Safety.** The checkpoint is a pickle, so it is signed with a secret kept
outside every world folder (:func:`_secret`) and refused unless the signature
matches: a world folder shared or imported from elsewhere cannot bring a
checkpoint that loads. The loader also accepts only the classes a checkpoint
holds. It is a derived cache: never backed up, exported or copied with the
world, and deleted at the start of every full rebuild's commit.

**The ground.** A second checkpoint, ``terrain.ckpt``, holds the world as it
stood just before the first hearth was chosen, keyed by everything the
ground reads and nothing the peoples do (:func:`terrain_inputs`). A rebuild
whose only changes are the Peoples settings, the realm roster, the drawn
towns and borders or the settlement, road, realm and place-of-power edits
starts at the civilisation phase (:func:`resume_terrain`). It is written by
the same full rebuilds and kept by the rebuilds that stood on it. A rebuild
whose only change is the planet's rainfall or temperature reads its terrain
back and solves the climate on it again (:func:`resume_climate_ground`,
world/climate_rebuild.py).
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import hmac
import io
import json
import os
import re
import pickle
import secrets
import sys
import time
import types
import zipfile
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np
from .config import omit_unused_ring_choices
from .windows_safe import atomic_write_bytes, replacing

SCHEMA_VERSION = 1
CACHE_DIR = ".stage-cache"
DATA_NAME = "simulation.ckpt"
SIGNATURE_NAME = "simulation.sig"
SECRET_NAME = "stage-cache.key"
PLATES_NAME = "plates.json"
TERRAIN_DATA_NAME = "terrain.ckpt"
TERRAIN_SIGNATURE_NAME = "terrain.sig"

#: Pipeline phases a resumed rebuild does not run.
SKIPPED_PHASES = ("tectonics", "sculpt", "climate", "glaciation", "hydrology", "climate_final",
                  "biomes", "resources", "civilisation", "fantasy")

#: The stage objects of the simulated world, as :func:`_simulate_world` names them.
STAGES = ("tec", "clim", "glacial", "hyd", "surface", "resources", "civ", "fant", "settle")

#: Arrays, and values holding arrays, that the second half reads, by class.
#: Everything else small is kept anyway; everything else large is dropped.
READ: Dict[str, frozenset] = {
    "Tectonics": frozenset({"btype", "hotspot_mask", "ridge_skeleton_mask", "terrain_import",
                            "plate_guide", "tectonic_guide_report",
                            # The archive's coastal_wear_m.
                            "coastal_wear_m"}),
    "Climate": frozenset({
        "observed_koppen", "observed_land_cover", "observed_temp_monthly", "observed_precip_monthly",
        "dist_to_sea", "precip_annual", "sst_anomaly", "temp_annual",
        "temp_coldest", "temp_warmest", "wind_u_annual", "wind_v_annual",
        "orbital_state", "population_frames", "season_weights",
        # The world summary's ice_sheet_area_km2 (worldbook.py).
        "ice_thickness_m",
        # The frozen sea's edge on the relief and biome sheets: its albedo
        # cooling follows the ice (world/sea_ice.py).
        "ice_fraction"}),
    "Hydrology": frozenset({
        "observed_named_rivers", "observed_lake_subcells", "observed_lake_fraction", "observed_shore_id",
        "channel_regime_id", "discharge_min_m3s", "discharge_peak_m3s", "drainage_basins",
        "drainage_km2",
        "flow_angle_rad", "is_major_river", "is_river", "lake", "lake_depth", "lake_id",
        "lake_nodes", "lake_outlet", "lake_regime_id", "river_courses", "river_reaches", "rivers",
        "salt_pan", "depression_basins", "deltas", "tides", "groundwater_storage_mm",
        # The archive's drowned and built coasts (world/coastal_forms.py,
        # world/coastal_deposits.py).
        "coastal_form_m", "coastal_deposit_m", "coastal_deposit_kind", "barrier_density",
        "spit_density", "reef_kind", "reef_density", "cay_density",
        # The lake outlets humid basins cut (world/basin_outlets.py), and
        # those of them the second pass cut, on the final climate.
        "outlet_incision_m", "outlet_incision_late_m",
        # A lake's outflow drawn on to a river it joins part-way along
        # (world/river_course.py with_lake_outflows) follows the routing.
        "channel_downstream",
        'groundwater_recharge_mm_yr', 'groundwater_baseflow_mm_yr',
        'surface_liquid_season_names', 'surface_liquid_seasonal_mm', 'surface_liquid_annual_mm',
        "terrain_slope_m_m",
        # The Settlement and Landmarks sheets trace their rivers on the
        # hydrology's own land and basins (world/render.py river_field,
        # _shown_water).
        "land", "drainage_basin_id"}),
    "SurfaceGeology": frozenset({"fertility", "soil_depth_m", "drainage", "rockiness"}),
    "GeologicalResources": frozenset({"development_potential"}),
    "Tides": frozenset({"stats"}),
    "Civilization": frozenset({"suitability", "towns", "secondary", "cradles", "contact",
                               # The lore measures a realm's nearest desert
                               # to the desert's ground (LoreForge._desert_ground_points).
                               "land", "biome"}),
    "Fantasy": frozenset({"id_map", "intensity", "leylines", "regions"}),
    "Settlements": frozenset({"land", "realm", "realm_seats", "roads", "road_ends",
                              "road_class", "road_kind", "railways", "river_services",
                              "river_service_ends", "river_service_reaches",
                              "river_service_direction", "river_service_class",
                              "walls", "canals",
                              "canal_mask", "sea_lanes",
                              "sea_lane_ends", "sea_lane_roles", "sea_lane_access", "forts", "realm_reach"}),
}

#: Large attributes of the ground's stage objects the peoples and the publishing
#: half read, by class (:func:`capture_terrain`), measured by recording every
#: attribute read after the boundary in full rebuilds with the peoples full,
#: authored (with a realm roster) and none, and with fantasy off, together
#: with :data:`READ` (atlas plates) and a deep-time foundation's arrays, which
#: only the archive reads. Anything else large is left out, and reading it
#: sends the rebuild back to tectonics (:class:`CheckpointMiss`).
TERRAIN_READ: Optional[Dict[str, frozenset]] = {
    "Tectonics": frozenset({
        "b_intensity", "btype", "continental_mask", "foundation",
        "foundation_crust_age_myr", "foundation_crust_thickness_km",
        "foundation_event_mask", "foundation_shelf_sea_myr", "foundation_warm_shelf_myr",
        "foundation_plate_group_id", "foundation_selected_age_myr",
        "foundation_terrane_id", "hotspot_mask", "igneous_province_intensity", "intent",
        "coastal_wear_m",
        # Read by the water routing and the surface geology a local rebuild
        # (world/local_rebuild.py) runs again.
        "craton_field", "is_boundary", "other_plate", "rel_speed",
        # The rift grabens whose lakes keep their depth when a local rebuild
        # cuts the edited basins' outlets again (world/basin_outlets.py).
        "rift_graben",
        "plate_id", "plates", "primary_ridge_anchors", "ridge_skeleton_mask",
        "terrain_import", "vel_e", "vel_n", "plate_guide", "tectonic_guide_report"}),
    "Climate": frozenset({
        "observed_koppen", "observed_land_cover", "observed_temp_monthly", "observed_precip_monthly",
        "current_solver", "current_u", "current_v", "dist_to_sea",
        "evaporation_annual_mm", "ice_fraction", "ice_thickness_m",
        "ice_target_temperature_offset_c", "land_evapotranspiration_mm", "moisture_provenance",
        "moisture_unresolved_fraction", "ocean_evaporation_mm", "orbital_state", "population_frames", "season_weights",
        "precip_annual", "precip_cold_season", "precip_driest",
        # A local rebuild (world/local_rebuild.py) classifies biomes again
        # from these, outside its window exactly as they were saved.
        "precip_cold_half", "precip_warm_half", "precip_warm_half_share",
        "precip_ocean_source_mm", "precip_recycled_source_mm", "precip_warm_season",
        "precip_unresolved_source_mm", "precip_wettest", "radiative_temperature_offset_c",
        "realized_ice_fraction", "seasons", "sst_anomaly", "temp_annual", "temp_coldest",
        "temp_warmest", "wind_u_annual", "wind_v_annual"}),
    "Glaciation": frozenset({
        "deposition_m", "erosion_m", "fjord_density", "ice_flux", "intensity",
        "lake_density_per_10000_km2", "lake_potential", "maximum_ice_thickness_m",
        "rebound_m"}),
    "Hydrology": frozenset({
        "observed_named_rivers", "observed_lake_subcells", "observed_lake_fraction", "observed_shore_id",
        "channel_bed_id", "channel_depth_m", "channel_downstream", "channel_morphology_id",
        "channel_regime_id", "channel_width_m", "conditioning", "conditioning_diagnostics",
        "deltas", "delta_routing", "depression_basins", "depression_depth", "depression_id",
        "discharge_m3yr", "discharge_mean_m3s", "discharge_min_m3s", "discharge_peak_m3s",
        "discharge_season_names", "discharge_season_weights", "discharge_seasonal_m3yr",
        "drainage_basin_id", "drainage_basins", "drainage_km2", "filled",
        "floodplain_width_km", "flow_angle_rad", "flow_fraction_a", "flow_fraction_b",
        "flow_receiver_a", "flow_receiver_b", "groundwater_storage_mm", "is_major_river",
        'groundwater_recharge_mm_yr', 'groundwater_baseflow_mm_yr',
        'surface_liquid_season_names', 'surface_liquid_seasonal_mm', 'surface_liquid_annual_mm',
        "is_river", "lake", "lake_connections", "lake_depth", "lake_id", "lake_nodes",
        "lake_outlet", "lake_regime_id", "max_slope", "permafrost_fraction",
        "terrain_slope_m_m", "terrain_slope_model_version",
        "permanence_index", "river_branches", "river_diagnostics",
        "river_courses", "river_geometry_diagnostics", "river_nodes", "river_reaches", "rivers",
        "routing_elevation", "runoff_annual_mm", "runoff_seasonal_mm", "salt_pan",
        "land", "sealed", "sealed_runoff_schema", "sealed_glacier_melt_mm_yr", "sealed_urban_loss_mm_yr", "built_ground_drains", "lake_routing", "terrain_repair_delta_m", "terrain_repair_before_m", "terrain_repair_protected",
        # A local rebuild wears an edit from the ground before erosion, and
        # adds a new river line's valley to the saved ones.
        "erosion_before_m", "line_valley_cut_m", "coastal_form_m", "outlet_incision_m",
        # And drowns valleys and reads mouths on the ground before the
        # outlets the second pass cut, as a full rebuild does.
        "outlet_incision_late_m",
        # And settles the edited basins' lakes on the first climate, where
        # it cuts their outlets again.
        "first_climate",
        "coastal_deposit_m", "coastal_deposit_kind", "barrier_density", "spit_density",
        "reef_kind", "reef_density", "cay_density",
        "snowmelt_fraction", "snowpack_mm", "snowpack_initial_mm", "snow_accumulation_mm_yr",
        "snow_reflection_season_names", "snow_reflection_seasonal_fraction",
        "stream_order", "substrate_permeability", "tides",
        "water"}),
    "Tides": frozenset({
        "coastal_range_m", "enabled", "intertidal", "intertidal_fraction", "stats", "tidal_range_m"}),
    "SurfaceGeology": frozenset({
        "bedrock_id", "crust_age_myr", "drainage", "fertility", "organic_carbon",
        "rockiness", "soil_depth_m", "soil_id", "lithology_id",
        "rock_family_id", "surface_cover_id", "present_ice_cover"}),
    "GeologicalResources": frozenset({
        "banded_iron_potential", "coal_potential", "copper_potential",
        "development_potential", "diversity", "early_primary_id", "early_prospectivity",
        "evaporites_potential",
        "geothermal_potential", "hydrocarbons_potential", "iron_potential",
        "precious_potential", "primary_id", "prospectivity", "strategic_potential",
        "uranium_potential", "lithium_potential", "rare_earths_potential",
        "bauxite_potential", "phosphate_potential", "diamonds_potential",
        "offshore_hydrocarbons_potential"}),
}

#: What the peoples and the publishing half read of each season: the season
#: panels, the wind maps and the archive's seasonal frames. The moisture
#: accounting kept beside them is read only by the climate itself.
SEASON_READ = frozenset({
    "declination_deg", "orbital_distance_au", "stellar_flux_wm2", "temperature",
    "pressure", "wind_u", "wind_v", "precip_raw", "precip_mm", "moisture_frames"})

#: Kept as names only: the second half counts the seasons and never reads them.
KEYS_ONLY = {("Climate", "seasons")}

#: Never kept: inputs from the world's last output that a later rebuild reads
#: afresh (see :func:`_fixed_point`).
NEVER = {("Settlements", "previous_seats"), ("Settlements", "previous_seat_rows"),
         ("Settlements", "seat_renumbering"), ("Settlements", "previous_capitals"),
         ("Settlements", "previous_realm"), ("Settlements", "seat_successors"),
         ("Settlements", "realms_ended"), ("Settlements", "previous_hearths")}

#: Top-level values of the simulated world the second half reads.
WORLD = ("elev", "land", "biome_id", "canopy", "aridity", "ground_surface", "dunes", "nation_brief",
         "physiography", "continuing", "feature_edit_report", "published", "health")

#: Written only by a full rebuild. A resumed one leaves them as they are, so
#: they must still be the files the checkpoint's rebuild wrote.
SIMULATION_OUTPUTS = (
    "world_data.npz", "02_biomes.png", "04_tectonics.png", "05_biome_key.png",
    "06_temperature_annual.png", "07_precipitation_annual.png",
    "07_precipitation_bands_v1.png", "08_seasonal_range.png", "09_aridity.png",
    "10_drainage.png", "11_ocean_currents.png", "13_seasonal_temperature.png",
    "14_seasonal_precipitation.png", "16_tidal_range.png", "17_soils.png",
    "18_glacial_legacy.png", "19_resources.png", "physiography.json",
    "aquifers.json", "domestication.json", "biogeographic_realms.json", "hydrology_graph.json",
    "tectonic_provenance.json", "orbital_forcing.json", "moisture_provenance.json", "climate_coupling.json",
    "ridge_skeleton.json", "ridge_skeleton.geojson",
    os.path.join("projection_sources", "02_biomes.png"),
    os.path.join("projection_sources", "17_soils.png"),
    os.path.join("projection_sources", "19_resources.png"),
)
#: Seasonal wind maps are named by season, so they are matched by prefix.
SIMULATION_OUTPUT_PREFIXES = ("15_winds_",)

#: An array with fewer elements than this is small enough to keep unasked.
LIGHT_ELEMENTS = 1024
#: Arrays at least this large travel beside the pickle, not inside it.
OUT_OF_BAND_BYTES = 16384


@dataclasses.dataclass(frozen=True)
class RecipePoint:
    """The last reusable boundary when changing grid.

    Even tectonics depends on cell count. Keep the compiled, pre-tier
    settings and resolved brief on the live job's pipe, never reload a
    pickle from the world. Each grid writes its own signed array points.
    """
    config: Any
    brief: Any
    preset: str

    def resume(self, directory, seed):
        if self.config.seed != seed:
            raise CheckpointMiss("The recipe belongs to a different seed")
        return dataclasses.replace(self.config, out_dir=directory), self.brief, [], self.preset


class CheckpointMiss(BaseException):
    """The second half read something the checkpoint did not keep.

    A ``BaseException`` on purpose: the maps, plates and lore catch
    ``Exception`` to keep one failure from sinking a rebuild, and a missing
    input must not become a quietly deferred plate.
    """


# ---------------------------------------------------------------------------
# Paths and the signing secret
# ---------------------------------------------------------------------------

def cache_dir(world_dir: str) -> str:
    return os.path.join(world_dir, CACHE_DIR)


def discard(world_dir: str, *, keep_terrain: bool = False) -> None:
    """Remove the checkpoint; the next rebuild runs in full.

    ``keep_terrain`` leaves the saved ground (:func:`resume_terrain`): a
    rebuild that started at the peoples replaces the simulated world, not the
    ground it stood on.
    """
    names = [SIGNATURE_NAME, DATA_NAME, PLATES_NAME]
    if not keep_terrain:
        from .stage_points import invalidate
        invalidate(world_dir)
        names += [TERRAIN_SIGNATURE_NAME, TERRAIN_DATA_NAME]
    for name in names:
        try:
            os.unlink(os.path.join(cache_dir(world_dir), name))
        except FileNotFoundError:
            pass
    try:
        os.rmdir(cache_dir(world_dir))
    except OSError:
        pass


def _secret_path() -> str:
    """Where this installation keeps the key it signs checkpoints with.

    Never inside a world folder, so a world brought from elsewhere cannot
    carry a signature this installation accepts. A test or portable build
    that sets the data directory keeps the key there.
    """
    from .paths import DATA_DIR_ENV, user_data_root
    override = os.environ.get(DATA_DIR_ENV)
    root = os.path.expanduser(override) if override else str(user_data_root())
    return os.path.join(root, SECRET_NAME)


def _secret(create: bool) -> Optional[bytes]:
    path = _secret_path()
    try:
        with open(path, "rb") as handle:
            value = handle.read().strip()
        if len(value) >= 32:
            return value
    except OSError:
        pass
    if not create:
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    value = secrets.token_hex(32).encode("ascii")
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        return _secret(create=False)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(value)
    return value


def _sign(secret: bytes, data: bytes) -> str:
    return hmac.new(secret, data, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------
# What the simulation reads: the key
# ---------------------------------------------------------------------------

def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_digest(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as handle:
            return _digest_bytes(handle.read())
    except OSError:
        return None


def _source_content_identity(root: str, *, packages=("world",),
                             importable_only: bool = False) -> str:
    """A byte snapshot of the local Python packages and top-level helpers."""
    rows = []

    def unreadable(error):
        raise error

    for package in packages:
        folder = os.path.join(root, package)
        if os.path.islink(folder):
            raise OSError("A linked source package has no qualified dependency closure")
        if package != "world" and not os.path.isdir(folder):
            continue
        for directory, dirs, files in os.walk(folder, onerror=unreadable):
            # Stage resolution only follows Python module names. Generated
            # checkout folders such as desktop/.build contain virtualenvs
            # and their links, but are outside that source inventory.
            dirs[:] = sorted(d for d in dirs if d != "__pycache__"
                             and (not importable_only or d.isidentifier()))
            if any(os.path.islink(os.path.join(directory, name)) for name in dirs):
                raise OSError("A linked source subtree has no qualified dependency closure")
            for name in sorted(files):
                if name.endswith(".py"):
                    path = os.path.join(directory, name)
                    rows.append((os.path.relpath(path, root), _content_sha256(path)))
        if not rows and package == "world":
            raise OSError("The application world source closure is unavailable")
    for name in sorted(os.listdir(root)):
        if name.endswith(".py"):
            rows.append((name, _content_sha256(os.path.join(root, name))))
    return _digest_bytes(_canonical(rows).encode())


def _content_sha256(path: str) -> str:
    """Read real bytes in bounded, unbuffered pieces; never trust stat data."""
    digest = hashlib.sha256()
    with open(path, "rb", buffering=0) as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@functools.lru_cache(maxsize=1)
def _process_code_identity() -> str:
    """One process's loaded-code boundary; mutable execution inputs are below.

    Versioned content keys intentionally do not translate old opaque/stat keys.
    An unreadable/unknown closure cannot qualify a persistent checkpoint.
    """
    import world
    try:
        if getattr(sys, "frozen", False):
            kind, digest = "frozen", _content_sha256(sys.executable)
        else:
            from .paths import project_root
            kind, digest = "source", _source_content_identity(str(project_root()))
    except OSError:
        return "unavailable-bytes-v2"
    return f"{kind}-bytes-v2:{world.__version__}:{digest}"


def _native_execution_identity() -> tuple:
    """Requested native transport/allocator bytes, not their file times.

    Native loading is process-cached. If its bytes/selection change after the
    process snapshot, do not tag old loaded code with a new on-disk identity.
    """
    from .transport_kernel import enabled, library_path
    path = library_path()
    try:
        digest = _content_sha256(str(path))
    except FileNotFoundError:
        digest = "absent"
    except OSError:
        digest = "unreadable:" + secrets.token_hex(16)
    from .allocator import _extension, wanted
    extension = _extension()
    allocator_digest = "absent"
    if extension is not None:
        try:
            allocator_digest = _content_sha256(str(extension.__file__))
        except (OSError, AttributeError):
            allocator_digest = "unreadable:" + secrets.token_hex(16)
    return enabled(), digest, wanted(), allocator_digest


@functools.lru_cache(maxsize=1)
def _process_execution_identity() -> tuple:
    import platform
    from importlib.metadata import PackageNotFoundError, version
    try:
        scipy_version = version("scipy")
    except PackageNotFoundError:
        scipy_version = "absent"
    return (sys.implementation.cache_tag, tuple(sys.version_info[:3]), sys.platform,
            platform.machine(), sys.byteorder, np.__version__, scipy_version,
            _native_execution_identity())


@functools.lru_cache(maxsize=1)
def _stage_inventory(root: str) -> str:
    # The exact inventory key is only used for memoizing a completed closure.
    # Unrelated changes may require recalculating that closure, but don't
    # invalidate either checkpoint unless its reached bytes have changed.
    from .checkpoint_sources import LOCAL_PACKAGES

    return _source_content_identity(root, packages=LOCAL_PACKAGES, importable_only=True)


def _cached_stage_digest(path, secret: bytes, source: str) -> Optional[str]:
    from .windows_safe import open_shared

    try:
        with open_shared(path, "rb") as handle:
            signature, payload = handle.read(1024).split(b"\n", 1)
        if not hmac.compare_digest(signature, _sign(secret, payload).encode()):
            return None
        prior_source, digest = payload.decode("ascii").split(":")
        if prior_source == source and re.fullmatch(r"(?:[0-9a-f]{64}){1,6}", digest):
            return digest
    except (OSError, ValueError, UnicodeError):
        pass
    return None


@functools.lru_cache(maxsize=2)
def _process_stage_identity(stage: str) -> str:
    """Bind one resumable boundary to its reached source for this process."""
    from .checkpoint_sources import LOCAL_PACKAGES, identity
    from .paths import project_root
    from .windows_safe import atomic_write_bytes
    import world

    root = project_root()
    try:
        snapshot = _stage_inventory(str(root))
    except OSError:
        return "unavailable-bytes-v2"
    cache = _secret_path() + f".source-v1-{stage}"
    # Include the format and Python parser version, as language revisions
    # may expose additional declarations for exactly the same source bytes.
    cache_key = _digest_bytes(_canonical(("prefix-v1", stage, snapshot, sys.implementation.cache_tag,
                                          tuple(sys.version_info[:3]))).encode())
    try:
        secret = _secret(create=False)
    except OSError:
        secret = None
    digest = _cached_stage_digest(cache, secret, cache_key) if secret else None
    if digest is None:
        try:
            digest = identity(root, stage)
        except OSError:
            return f"stage-source-full-v1:{stage}:{world.__version__}:{snapshot}"
        try:
            current = _source_content_identity(str(root), packages=LOCAL_PACKAGES,
                                               importable_only=True)
            if snapshot != current:
                return "unavailable-bytes-v2"
        except OSError:
            return "unavailable-bytes-v2"
        try:
            secret = secret or _secret(create=True)
            if secret:
                payload = f"{cache_key}:{digest}".encode()
                atomic_write_bytes(cache, _sign(secret, payload).encode() + b"\n" + payload)
        except OSError:
            pass
    return f"stage-source-v1:{stage}:{world.__version__}:{digest}"


def _processor(backend: Optional[str] = None) -> str:
    """The processor results are computed on, as a stable key part.

    CPU is ``"cpu"``. Experimental Metal is not bitwise CPU-equivalent and
    qualifies its kernels by local checks, so its results never mix with
    CPU ones; but it used to make every key a fresh random token, so with
    Metal selected no checkpoint, name draft or kept product ever qualified
    and every edit was a whole rebuild. It is its own key instead, named by
    the device its kernels run on."""
    from . import gpu_acceleration
    backend = gpu_acceleration.choice() if backend is None else str(backend)
    if backend == "cpu":
        return "cpu"
    device = None
    if backend == "metal":
        try:
            device = gpu_acceleration.status().get("device")
        except Exception:  # noqa: BLE001 - an unreadable device is its own key
            device = None
    return f"{backend}:{device or 'unavailable'}"


def _processor_part(processor: str) -> str:
    # CPU keys keep the form they always had; another processor is named.
    return "" if processor == "cpu" else ":processor-v1:" + processor


def _epoch_runtime() -> Optional[tuple]:
    """The runtime an installed build's epoch keys bind: Python, NumPy,
    SciPy and whether the native transport kernel and allocator are in use,
    not their bytes, which every build links anew (world/transport_kernel.py
    reproduces the NumPy reference bit for bit; an allocator moves no
    number). None when the native files changed under this process."""
    runtime = _process_execution_identity()
    native = _native_execution_identity()
    if native != runtime[-1]:
        return None
    transport_enabled, _transport, allocator_wanted, _allocator = native
    return runtime[:-1] + (bool(transport_enabled), bool(allocator_wanted))


def _story_code_fingerprint(processor: str) -> str:
    """The code part of an installed build's story keys.

    The simulation checkpoint, name drafts and alternatives, river courses,
    sea lanes, atlas plates and publication reuse all bound the executable's
    bytes, so each update threw every one away. They bind the story epoch
    instead (world/build_stamp.py ``story_epoch``): the generator epoch, the
    story epoch and the release line, so a patch keeps them unless it says
    it changed what they hold."""
    from .build_stamp import story_epoch
    runtime = _epoch_runtime()
    if runtime is None:
        return "unqualified-bytes-v2:" + secrets.token_hex(16)
    return (f"story-epoch-v1:{story_epoch()}:runtime-v1:"
            + _digest_bytes(_canonical(runtime).encode()) + _processor_part(processor))


def _code_fingerprint(stage: Optional[str] = None, backend: Optional[str] = None) -> str:
    """Loaded code by bytes, with execution policy checked on every use.

    Touch-only copies retain identity. Real byte changes, even with the same
    size and timestamps, miss in the next process. Source identity remains a
    process snapshot as before; runtime/backend choices are not frozen by it.
    The processor (``backend``, else the machine's choice) is part of every
    key (:func:`_processor`). An installed build binds epochs, not bytes:
    the ground's for the terrain, the story's for everything else.
    """
    processor = _processor(backend)
    if getattr(sys, "frozen", False):
        if stage == "terrain":
            return _ground_identity(processor)
        return _story_code_fingerprint(processor)
    source = _process_stage_identity(stage) if stage else _process_code_identity()
    runtime = _process_execution_identity()
    native = _native_execution_identity()
    if source == "unavailable-bytes-v2" or native != runtime[-1]:
        return "unqualified-bytes-v2:" + secrets.token_hex(16)
    return (source + ":runtime-v1:" + _digest_bytes(_canonical(runtime).encode())
            + _processor_part(processor))


def _grid_backend(grid: Any) -> Optional[str]:
    # A running grid keeps the processor chosen at construction: switching
    # the machine back to CPU must not bless fields computed using Metal.
    if grid is None or not hasattr(grid, "gpu_backend"):
        return None
    return str(getattr(grid, "gpu_backend") or "cpu")


def _grid_code_fingerprint(grid: Any = None, stage: Optional[str] = None) -> str:
    return _code_fingerprint(stage, _grid_backend(grid))


def _ground_identity(processor: str) -> str:
    from .build_stamp import ground_epoch
    runtime = _epoch_runtime()
    if runtime is None:
        return "unqualified-bytes-v2:" + secrets.token_hex(16)
    return (f"ground-epoch-v1:{ground_epoch()}:runtime-v1:"
            + _digest_bytes(_canonical(runtime).encode()) + _processor_part(processor))


def _ground_code_fingerprint(grid: Any = None) -> str:
    """The code part of the saved ground's key.

    A source checkout binds the code's bytes (:func:`_grid_code_fingerprint`).
    An installed build binds the ground's generator epoch and the runtime it
    runs on (:func:`_epoch_runtime`). The processor rules are the source
    checkout's: each processor is its own key.
    """
    if not getattr(sys, "frozen", False):
        return _grid_code_fingerprint(grid, "terrain")
    return _ground_identity(_processor(_grid_backend(grid)))


def _build_identity() -> Dict[str, Any]:
    """The build that saves a checkpoint, as its world stamp names it."""
    from .build_stamp import current_stamp
    return current_stamp()


def _clear_code_identity() -> None:
    _process_code_identity.cache_clear()
    _process_stage_identity.cache_clear()
    _stage_inventory.cache_clear()
    _process_execution_identity.cache_clear()


# Keep the process-identity inspection/reset interface used by support/tests.
_code_fingerprint.cache_clear = _clear_code_identity
_code_fingerprint.cache_info = _process_code_identity.cache_info


def _referenced_file(cfg: Any, field: str) -> Optional[str]:
    value = str(getattr(cfg, field, "") or "").strip()
    if not value:
        return None
    path = os.path.expanduser(value)
    if not os.path.isabs(path) and getattr(cfg, "out_dir", None):
        joined = os.path.join(str(cfg.out_dir), path)
        if os.path.exists(joined):
            path = joined
    return path


def _referenced_files(cfg: Any) -> Dict[str, Optional[str]]:
    """Digests of the files the settings name, and of what a foundation names."""
    out: Dict[str, Optional[str]] = {}
    for field in ("geologic_foundation_path", "tectonic_intent_path", "terrain_heightmap_path"):
        path = _referenced_file(cfg, field)
        if path is None:
            continue
        out[field] = _file_digest(path)
        if field == "terrain_heightmap_path":
            from .tectonic_guide import sidecar_path as plate_sidecar
            # Missing is a real state: deleting or adding the authored plate
            # archive must invalidate cached ground before its next build.
            out[f"{field}:tectonic_guide"] = _file_digest(plate_sidecar(path))
            # So must the mountain guide beside it (world/mountain_guide.py).
            from .mountain_guide import sidecar_path as mountain_sidecar
            out[f"{field}:mountain_guide"] = _file_digest(mountain_sidecar(path))
        if field == "geologic_foundation_path" and os.path.isfile(path):
            # The manifest names its arrays beside it.
            try:
                with open(path, encoding="utf-8") as handle:
                    manifest = json.load(handle)
            except (OSError, ValueError):
                manifest = {}
            folder = os.path.dirname(path)
            for key, name in sorted((manifest or {}).items()):
                if key.endswith("_file") and isinstance(name, str):
                    out[f"{field}:{key}"] = _file_digest(os.path.join(folder, name))
            for name in ("selected_foundation.npz",):
                out[f"{field}:{name}"] = _file_digest(os.path.join(folder, name))
    return out


#: Author files the simulation reads, beside the settings and the edits.
AUTHOR_FILES = ("world_brief.json", "nation_brief.json", "terrain_import_recipe.json")


def brief_simulation_inputs(out_dir: str) -> Dict[str, Any]:
    """The part of the World Brief the simulation reads, as it reads it.

    Once a world is built that is only the climates it places on the land
    (world/climate_zones.load_zones, in the climate phase). The rest of the
    brief was compiled into ``world_config.json`` when the world was made,
    and a rebuild reads none of it but the tongues, which the names read
    afresh in the publishing half a resumed rebuild runs anyway; the thesis
    and the rules are the library's, the search's and the atlas's. Measured
    by recording every read of the saved brief, phase by phase, in a full
    rebuild (tests/test_stage_checkpoint.py), so rewording a thesis keeps the
    simulated world.
    """
    from .climate_zones import load_zones
    return {"climate_zones": load_zones(out_dir)}


def _brief_digest(out_dir: str) -> str:
    return _digest_bytes(_canonical(brief_simulation_inputs(out_dir)).encode())


def _author_digest(out_dir: str, name: str) -> Optional[str]:
    if name == "world_brief.json":
        return _brief_digest(out_dir)
    if name == "terrain_import_recipe.json":
        return _recipe_digest(out_dir, RECIPE_ROAD_PARTS)
    return _file_digest(os.path.join(out_dir, name))


def _realm_powers_digest(out_dir: str) -> Optional[str]:
    """The generated nations' claims on ground (lore_overrides ``realm_powers``),
    the one part of the lore edits the realm flood reads."""
    from .manifest import read_json
    from .nation_brief import powers_by_realm
    powers = powers_by_realm(read_json(os.path.join(out_dir, "lore_overrides.json"), {}) or {})
    return _digest_bytes(_canonical(powers).encode()) if powers else None


def _sky_moons_digest(out_dir: str) -> Optional[str]:
    """The extra moons of the world's sky as the tides read them
    (world/tides.py ``extra_moon_ranges``); None with none."""
    if not os.path.isfile(os.path.join(out_dir, "sky_scenario.json")):
        return None
    from .sky_observatory import load
    try:
        moons = load(out_dir)["moons"]
    except (OSError, ValueError):
        return None
    if not moons:
        return None
    read = [{key: moon[key] for key in ("name", "mass_lunar", "distance_km", "inclination_deg")}
            for moon in moons]
    return _digest_bytes(_canonical(read).encode())


def _protection_digest(protection: Any) -> Optional[str]:
    if protection is None:
        return None
    mask = np.ascontiguousarray(protection.mask)
    values = np.ascontiguousarray(protection.values)
    return _digest_bytes(mask.tobytes() + b"|" + values.tobytes())


def _continuity_inputs(names_before: Optional[Mapping[str, Any]], story_seed: int,
                       name_continuity: bool) -> Any:
    """The parts of the world's last names the simulation reads."""
    if not name_continuity:
        return None
    from .name_continuity import applies
    if not applies(names_before, story_seed):
        return {"applies": False}
    sites = (names_before or {}).get("sites") or {}
    return {"applies": True, "cities": sites.get("cities") or {},
            "realm_seats": sites.get("realm_seats") or {}}


def _frame_input(previous_summary: Mapping[str, Any]) -> Any:
    frame = (previous_summary or {}).get("frame")
    if not frame:
        return None
    return {"seam_shift_cells": frame.get("seam_shift_cells")}


#: Settings only the publishing half of a build reads. A change to one of
#: them leaves the simulation as it was, so it is not part of the key: turning
#: generated lore off on a saved world rebuilds the story, not the planet.
PUBLISH_ONLY_FIELDS = frozenset({
    "generated_lore", "generated_languages",
    # Read only by world/names.NameForge, which runs in the publishing half.
    "name_max_syllables", "name_apostrophe_policy", "name_family_min",
    "name_family_max", "name_family_relation", "name_allowed_families",
    "name_forbidden_families",
})


#: Where the world is saved, not what it is. A world's folder follows its
#: name (world/world_move.py), and a saved simulation must still answer the
#: rebuild after the move, so the folder is no part of either key.
LOCATION_FIELDS = frozenset({"out_dir"})
WILDLIFE_FIELDS = frozenset({"custom_species", "ecosystem_mode"})


def _simulated_config(cfg: Any) -> Dict[str, Any]:
    from .custom_biomes import signature_envelopes

    result = {key: value for key, value in omit_unused_ring_choices(dataclasses.asdict(cfg)).items()
              if key not in PUBLISH_ONLY_FIELDS and key not in LOCATION_FIELDS and key not in WILDLIFE_FIELDS}
    signatures = signature_envelopes(cfg)
    if signatures:
        result["signature_envelopes"] = signatures
    return result


def head_inputs(ctx: SimpleNamespace, *, cfg: Any = None, overrides: Any = None,
                protection: Any = "ctx", names_before: Any = "ctx",
                previous_summary: Any = None,
                name_continuity: Optional[bool] = None) -> Dict[str, Any]:
    """Everything the simulation reads, as digests, for one rebuild."""
    name_continuity = bool(ctx.name_continuity if name_continuity is None else name_continuity)
    cfg = ctx.cfg if cfg is None else cfg
    overrides = ctx.overrides_data if overrides is None else overrides
    protection = ctx.terrain_protection if protection == "ctx" else protection
    names_before = ctx.names_before if names_before == "ctx" else names_before
    previous_summary = ctx.previous_summary if previous_summary is None else previous_summary
    edits = {key: value for key, value in (overrides or {}).items() if key != "custom_pois"}
    from .candidate_build import checkpoint_inputs
    return {
        **checkpoint_inputs(ctx.out_dir),
        "schema": SCHEMA_VERSION,
        "code": _grid_code_fingerprint(getattr(ctx, "grid", None), "simulation"),
        "seed": int(ctx.seed),
        "name_continuity": name_continuity,
        "config": _digest_bytes(_canonical(_simulated_config(cfg)).encode()),
        "edits": _digest_bytes(_canonical(edits).encode()),
        "protection": _protection_digest(protection),
        "files": {name: _author_digest(ctx.out_dir, name) for name in AUTHOR_FILES},
        "realm_powers": _realm_powers_digest(ctx.out_dir),
        "sky_moons": _sky_moons_digest(ctx.out_dir),
        "referenced": _referenced_files(cfg),
        "continuity": _digest_bytes(_canonical(_continuity_inputs(
            names_before, ctx.story_seed, name_continuity)).encode()),
        "frame": _frame_input(previous_summary),
    }


def _key(components: Mapping[str, Any]) -> str:
    return _digest_bytes(_canonical(components).encode())


def _changed(before: Mapping[str, Any], after: Mapping[str, Any]) -> List[str]:
    return sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))


# ---------------------------------------------------------------------------
# Capturing the simulated world when the simulation ends
# ---------------------------------------------------------------------------

def _heavy(value: Any, depth: int = 0, seen: Optional[set] = None) -> bool:
    """Whether a value holds an array too large to keep without being asked."""
    if isinstance(value, np.ndarray):
        return value.size >= LIGHT_ELEMENTS
    if depth > 4:
        return False
    seen = set() if seen is None else seen
    if id(value) in seen:
        return False
    seen.add(id(value))
    if isinstance(value, Mapping):
        return any(_heavy(item, depth + 1, seen) for item in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_heavy(item, depth + 1, seen) for item in value)
    state = getattr(value, "__dict__", None)
    if isinstance(state, dict) and not isinstance(value, type):
        return any(_heavy(item, depth + 1, seen) for item in state.values())
    return False


class _KeysOnly(dict):
    """A mapping that remembers its keys and refuses its values."""

    @classmethod
    def of(cls, mapping: Mapping[str, Any]) -> "_KeysOnly":
        return cls((key, None) for key in mapping)

    def _refuse(self, *_args, **_kwargs):
        raise CheckpointMiss("the values of a mapping kept as names only")

    __getitem__ = get = values = items = _refuse

    def __reduce__(self):
        return (_keys_only, (tuple(dict.keys(self)),))


def _keys_only(keys: Tuple[str, ...]) -> _KeysOnly:
    return _KeysOnly((key, None) for key in keys)


class _PartMapping(dict):
    """A mapping that kept some of its values and refuses the rest.

    Reading a key it left out raises :class:`CheckpointMiss`, and so does
    walking it: a loop over a season would silently see fewer fields.
    """

    @classmethod
    def of(cls, mapping: Mapping[str, Any], keep: Iterable[str]) -> "_PartMapping":
        keep = set(keep)
        # A season read back from the saved ground (a local rebuild keeps
        # them) goes on refusing what it already left out.
        dropped = set(getattr(mapping, "_dropped", ()))
        items = dict.items(mapping) if isinstance(mapping, _PartMapping) else mapping.items()
        part = cls((key, value) for key, value in items if key in keep)
        part._dropped = frozenset(dropped | {key for key, _value in
                                             (dict.items(mapping) if isinstance(mapping, _PartMapping)
                                              else mapping.items()) if key not in keep})
        return part

    def __getitem__(self, key):
        if key in getattr(self, "_dropped", ()):
            raise CheckpointMiss(f"the season field {key!r}")
        return dict.__getitem__(self, key)

    def get(self, key, default=None):
        if key in getattr(self, "_dropped", ()):
            raise CheckpointMiss(f"the season field {key!r}")
        return dict.get(self, key, default)

    def __contains__(self, key):
        return dict.__contains__(self, key) or key in getattr(self, "_dropped", ())

    def _refuse(self, *_args, **_kwargs):
        raise CheckpointMiss("a season walked field by field")

    __iter__ = keys = values = items = _refuse

    def __len__(self):
        return dict.__len__(self) + len(getattr(self, "_dropped", ()))

    def __reduce__(self):
        return (_part_mapping, (dict(dict.items(self)), tuple(sorted(self._dropped))))


def _part_mapping(kept: Dict[str, Any], dropped: Tuple[str, ...]) -> _PartMapping:
    part = _PartMapping(kept)
    part._dropped = frozenset(dropped)
    return part


def _round_to_archive(value: np.ndarray) -> None:
    """Round a float field in place to the precision the archive keeps."""
    if value.dtype == np.float64 and value.flags.writeable:
        value[...] = value.astype(np.float32)


def round_ground(grid: Any, *objects: Any) -> None:
    """Round the stage objects' float fields in place to the archive's precision.

    A rebuild rounds the climate, the plates and the ice this way before its
    final water routing, so the routing reads what the saved ground holds and
    a local rebuild (world/local_rebuild.py) that routes the saved ground again
    finds the same rivers, ties and all. The grid's own fields are left alone,
    even where a stage object holds them.
    """
    skip = {id(value) for value in vars(grid).values() if isinstance(value, np.ndarray)}

    def visit(value: Any, depth: int) -> None:
        if isinstance(value, np.ndarray):
            if value.size >= LIGHT_ELEMENTS and id(value) not in skip:
                _round_to_archive(value)
        elif depth < 4 and isinstance(value, dict):
            # The dict's own values: a season read back from a checkpoint
            # refuses to be walked (_PartMapping), but holds only what it kept.
            for item in dict.values(value):
                visit(item, depth + 1)
        elif depth < 4 and isinstance(value, (list, tuple)):
            for item in value:
                visit(item, depth + 1)

    for obj in objects:
        if obj is not None:
            visit(vars(obj), 0)


# These saved fields deliberately retain float64. A difference of float32
# heights need not itself be exactly representable in float32.
EXACT_ARCHIVE_FIELDS = frozenset({('Hydrology', 'terrain_repair_delta_m'),
                                   ('Hydrology', 'coastal_form_m'),
                                   ('Hydrology', 'outlet_incision_m'),
                                   ('Hydrology', 'outlet_incision_late_m'),
                                   ('Hydrology', 'coastal_deposit_m')})


def _stage_objects(sim: SimpleNamespace) -> List[Any]:
    objects = [getattr(sim, name) for name in STAGES if getattr(sim, name, None) is not None]
    tides = getattr(getattr(sim, "hyd", None), "tides", None)
    if tides is not None:
        objects.append(tides)
    return objects


def _cut(obj: Any, kept_whole: set,
         reads: Optional[Mapping[str, frozenset]] = READ,
         keys_only: Iterable[Tuple[str, str]] = KEYS_ONLY) -> Tuple[Dict[str, Any], Tuple[str, ...]]:
    """The attributes of one stage object worth keeping, and those dropped.

    ``kept_whole`` holds the ids of what is always kept: the other stage
    objects (cut down themselves) and the grid and settings, which the resumed
    rebuild supplies afresh. ``reads`` names, by class, the large attributes
    worth keeping; ``None`` keeps every one. ``keys_only`` names the mappings
    kept as their keys alone.
    """
    cls = _base_class(type(obj)).__name__
    read = None if reads is None else reads.get(cls, frozenset())
    kept: Dict[str, Any] = {}
    # A stage read back from the saved ground already refuses what that
    # checkpoint left out; it goes on refusing it from this one.
    dropped = list(getattr(type(obj), "_checkpoint_missing", ()))
    for name, value in vars(obj).items():
        if (cls, name) in NEVER:
            dropped.append(name)
        elif (cls, name) in keys_only and isinstance(value, Mapping):
            kept[name] = _KeysOnly.of(value)
        elif read is None or name in read or id(value) in kept_whole or not _heavy(value):
            kept[name] = value
        else:
            dropped.append(name)
    return kept, tuple(sorted(dropped))


def _restore_stage(cls: type, dropped: Tuple[str, ...]) -> Any:
    return object.__new__(_shell(cls, dropped))


def _base_class(cls: type) -> type:
    """The stage's own class, under the shell a checkpoint put round it."""
    return getattr(cls, "_checkpoint_base", cls)


_SHELLS: Dict[Tuple[type, Tuple[str, ...]], type] = {}


def _shell(cls: type, dropped: Tuple[str, ...]) -> type:
    """A subclass that refuses the attributes the checkpoint left out."""
    cls = _base_class(cls)
    key = (cls, tuple(dropped))
    shell = _SHELLS.get(key)
    if shell is not None:
        return shell
    missing = frozenset(dropped)
    original = cls.__dict__.get("__getattr__")

    def __getattr__(self, name):
        if name in missing:
            raise CheckpointMiss(f"{cls.__name__}.{name}")
        if original is not None:
            return original(self, name)
        raise AttributeError(f"{cls.__name__!r} object has no attribute {name!r}")

    def __setstate__(self, state):
        self.__dict__.update(state)

    namespace: Dict[str, Any] = {"__getattr__": __getattr__, "__setstate__": __setstate__,
                                 "__module__": cls.__module__, "__qualname__": cls.__qualname__,
                                 "_checkpoint_base": cls,
                                 "_checkpoint_missing": tuple(sorted(missing))}
    for name in missing:
        if hasattr(cls, name):
            # A class-level default would answer for the missing value.
            def refuse(self, _name=name):
                raise CheckpointMiss(f"{cls.__name__}.{_name}")
            namespace[name] = property(refuse)
    shell = type(cls.__name__, (cls,), namespace)
    _SHELLS[key] = shell
    return shell


class _Pickler(pickle.Pickler):
    def __init__(self, file, ctx: SimpleNamespace, stages: Dict[int, Tuple[Any, Dict[str, Any], Tuple[str, ...]]],
                 round_floats: bool = False):
        super().__init__(file, protocol=5, buffer_callback=self._buffer)
        self.ctx = ctx
        self.stages = stages
        self.round_floats = round_floats
        self.exact_archive_ids = {
            id(value) for obj, state, _dropped in stages.values()
            for name, value in state.items()
            if (_base_class(type(obj)).__name__, name) in EXACT_ARCHIVE_FIELDS}
        self.buffers: List[np.ndarray] = []

    def persistent_id(self, obj):
        if obj is self.ctx.grid:
            return "grid"
        if obj is self.ctx.cfg:
            return "cfg"
        if obj is self.ctx.story_cfg:
            return "story_cfg"
        if isinstance(obj, (types.FunctionType, types.MethodType)) and "<" in getattr(obj, "__qualname__", ""):
            # Progress callbacks and other closures belong to the run, not the world.
            return "none"
        return None

    def reducer_override(self, obj):
        entry = self.stages.get(id(obj))
        if entry is not None and entry[0] is obj:
            _obj, state, dropped = entry
            return (_restore_stage, (_base_class(type(obj)), dropped), state)
        if (self.round_floats and isinstance(obj, np.ndarray) and obj.size >= LIGHT_ELEMENTS
                and id(obj) not in self.exact_archive_ids):
            # Everything the saved ground holds is read from here on at the
            # archive's precision, simulated or read back alike.
            _round_to_archive(obj)
        return NotImplemented

    def _buffer(self, buffer: pickle.PickleBuffer):
        array = np.asarray(buffer)
        if array.nbytes < OUT_OF_BAND_BYTES:
            return True
        self.buffers.append(array)
        return None


@dataclasses.dataclass
class Capture:
    state: bytes
    buffers: List[np.ndarray]
    digests: List[str]
    placed_order: Dict[str, List[Any]]
    kept_order: Dict[str, List[Any]]
    #: What :func:`pack` worked out before the archive was in its place.
    packed: Optional["Packed"] = None


@dataclasses.dataclass
class Packed:
    """Where a :class:`Capture`'s arrays are kept, and the ones the archive
    does not hold compressed already. It answers for the archive whose
    ``index`` it was read against, and for no other."""
    index: Dict[Tuple[Tuple[int, ...], str, str], str]
    specs: List[Dict[str, Any]]
    digests: Dict[str, str]
    streams: Dict[str, bytes]


def _array_digest(array: np.ndarray) -> str:
    return hashlib.blake2b(np.ascontiguousarray(array).view(np.uint8), digest_size=20).hexdigest()


#: Threads a checkpoint's array digests are taken on: the hash lets go of
#: the interpreter, and a Full world's held fields are a few hundred MB.
DIGEST_WORKERS = 4


def _digests(arrays: List[np.ndarray]) -> List[str]:
    """:func:`_array_digest` of each array, in order, side by side."""
    arrays = list(arrays)
    if len(arrays) < 2:
        return [_array_digest(array) for array in arrays]
    from .generation_performance import SidePool
    with SidePool(max_workers=DIGEST_WORKERS, thread_name_prefix="checkpoint-digest") as pool:
        return list(pool.map(_array_digest, arrays))


def capture(ctx: SimpleNamespace, sim: SimpleNamespace) -> Capture:
    """Round the fields the second half reads, then hold the simulated world."""
    from .custom_biomes import SIGNATURE_GROUND_FIELDS

    objects = _stage_objects(sim)
    kept_whole = {id(obj) for obj in objects} | {id(ctx.grid), id(ctx.cfg), id(ctx.story_cfg)}
    stages = {}
    for obj in objects:
        kept, dropped = _cut(obj, kept_whole)
        for name, value in kept.items():
            if (isinstance(value, np.ndarray) and value.size >= LIGHT_ELEMENTS
                    and (_base_class(type(obj)).__name__, name) not in EXACT_ARCHIVE_FIELDS):
                _round_to_archive(value)
        stages[id(obj)] = (obj, kept, dropped)
    for name in ("elev", "canopy", "aridity"):
        value = getattr(sim, name)
        if isinstance(value, np.ndarray):
            _round_to_archive(value)
    world = {name: getattr(sim, name) for name in STAGES}
    world.update({name: getattr(sim, name) for name in WORLD})
    world.update({name: getattr(sim, name) for name in SIGNATURE_GROUND_FIELDS if hasattr(sim, name)})
    stream = io.BytesIO()
    pickler = _Pickler(stream, ctx, stages)
    pickler.dump(world)
    civ = sim.civ
    from .name_continuity import SETTLEMENT_LISTS
    return Capture(
        state=stream.getvalue(), buffers=pickler.buffers,
        digests=_digests(pickler.buffers),
        placed_order=sim.placed_order,
        kept_order={attribute: list(getattr(civ, attribute, None) or [])
                    for _prefix, attribute in SETTLEMENT_LISTS})


# ---------------------------------------------------------------------------
# Saving, when a full rebuild finishes
# ---------------------------------------------------------------------------

def _fixed_point(ctx: SimpleNamespace, sim: SimpleNamespace, held: Capture) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any], str]:
    """The key for the next rebuild, what it would decide afresh, or why not.

    The simulation reads back three things the rebuild itself rewrites: where
    each town stood (so a town that is still the same place keeps its number,
    and its site unless its ground changed), the seam of the map, and the
    preserved-terrain snapshot. A checkpoint is only good for the next
    rebuild if reading them back would lead to the same simulation, so each
    is checked here by asking the same question the next rebuild would ask.
    """
    from . import name_continuity as continuity
    from .override import _resolved_config_for_world, get_world_overrides
    from .terrain_protection import TerrainProtection
    from .region_briefs import terrain_operations
    from .frame import resolve_seam_shift
    from .manifest import read_json

    out_dir = ctx.out_dir
    cfg = _resolved_config_for_world(out_dir, ctx.seed, ctx.preset, {})
    overrides = get_world_overrides(out_dir)
    try:
        protection = TerrainProtection.from_world(
            ctx.grid, out_dir, list(overrides.get("elevation_nudges", []))
            + [op for op in terrain_operations(overrides.get("region_briefs", []))
               if op.get("mode") == "protect"])
    except (OSError, ValueError, KeyError) as exc:
        return None, {}, f"the preserved terrain could not be read back ({exc})"
    # A new world's next rebuild is an ordinary one, which keeps names; the
    # world was built without any to keep. It may start at the names only if
    # keeping them would number every town and seat as the build did.
    generation = bool(getattr(ctx, "generation", False))
    next_continuity = True if generation else bool(ctx.name_continuity)
    names_after = continuity.previous(out_dir) if next_continuity else None
    summary_after = read_json(os.path.join(out_dir, "world_summary.json"), {}) or {}
    before = head_inputs(ctx, name_continuity=next_continuity)
    after = head_inputs(ctx, cfg=cfg, overrides=overrides, protection=protection,
                        names_before=names_after, previous_summary=summary_after,
                        name_continuity=next_continuity)
    changed = [key for key in _changed(before, after) if key not in ("continuity", "frame")]
    if changed:
        return None, {}, "the rebuild changed what it reads: " + ", ".join(changed)

    decided: Dict[str, Any] = {}
    # The seam: a recorded shift is reused as it stands.
    intent = getattr(sim.tec, "intent", None)
    shift, record = resolve_seam_shift(
        ctx.grid, sim.land, cfg, intent, summary_after.get("frame"),
        terrain_import=bool(str(getattr(cfg, "terrain_heightmap_path", "") or "").strip()))
    if int(shift) != int(sim.seam_shift):
        return None, {}, "the map seam would move"
    decided["frame_record"] = record

    # Town numbers: the next rebuild pairs the placement's own order with
    # where each town now stands. It must come back to this rebuild's order.
    continuing = continuity.applies(names_after, ctx.story_seed) if next_continuity else False
    if bool(continuing) != bool(sim.continuing) and not (generation and continuing):
        return None, {}, "name continuity would start or stop"
    decided["continuing"] = bool(continuing)
    decided["settlement_order"] = None
    if continuing:
        placed = SimpleNamespace(**{attribute: list(rows) for attribute, rows in held.placed_order.items()})
        placed.cradles = list(getattr(sim.civ, "cradles", None) or [])
        order = continuity.keep_places(names_after, placed, ctx.grid, float(cfg.radius_km))
        for attribute, rows in held.kept_order.items():
            if attribute == "cradles":
                continue
            again = getattr(placed, attribute, None) or []
            if len(again) != len(rows) or any(a is not b for a, b in zip(again, rows)):
                return None, {}, "towns would be numbered differently"
        decided["settlement_order"] = order
        # Town sites: the next rebuild holds each settlement where this one
        # left it (Civilization.previous). It must choose this placement again.
        standing = continuity.previous_cells(names_after, ctx.grid)
        if (standing != getattr(sim.civ, "standing_next", standing)
                or not getattr(sim.civ, "settled", True)):
            return None, {}, "towns held to their sites would be placed differently"
        renumbering = getattr(sim.settle, "seat_renumbering", None)
        if renumbering is not None:
            seats = ((names_after or {}).get("sites") or {}).get("realm_seats") or {}
            again = continuity.seat_order(renumbering["natural"], len(sim.civ.cradles), seats,
                                          ctx.grid, float(ctx.grid.radius_km),
                                          previous_rows=continuity.previous_grid_rows(names_after))
            if again != renumbering["order"]:
                return None, {}, "realm seats would be numbered differently"
    return after, decided, ""


#: What a natural region is called is the names' (the author's region
#: renames and a lexicon respelling rewrite it in place); everything else in
#: the report is the simulation's.
REGION_NAME_KEYS = ("name", "generated_name")


def _physiography_digest(path: str) -> Optional[List[Any]]:
    try:
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
    except (OSError, ValueError):
        return None
    if isinstance(report, dict) and isinstance(report.get("regions"), list):
        report = dict(report, regions=[
            {key: value for key, value in row.items() if key not in REGION_NAME_KEYS}
            if isinstance(row, dict) else row for row in report["regions"]])
    return [_digest_bytes(_canonical(report).encode())]


def _output_stats(out_dir: str) -> Dict[str, Optional[List[int]]]:
    names = list(SIMULATION_OUTPUTS)
    from .data_sheets import info
    if info(out_dir):
        # A first view must never invalidate the simulation checkpoint.
        names = [name for name in names if not name.endswith('.png')]
    else:
        names.extend(_wind_outputs(out_dir))
    return _output_stamps(out_dir, names)


def _wind_outputs(out_dir):
    names = []
    try:
        names += sorted(name for name in os.listdir(out_dir)
                        if name.startswith(SIMULATION_OUTPUT_PREFIXES))
    except OSError:
        pass
    return names


def _output_stamps(out_dir, names):
    out: Dict[str, Optional[List[int]]] = {}
    for name in names:
        if name == "physiography.json":
            out[name] = _physiography_digest(os.path.join(out_dir, name))
            continue
        try:
            stat = os.stat(os.path.join(out_dir, name))
            out[name] = [int(stat.st_size), int(stat.st_mtime_ns)]
        except OSError:
            out[name] = None
    return out


#: The last archive indexed, by its file's identity: both checkpoints of a
#: build index the same world_data.npz, which is only ever replaced whole.
_NPZ_INDEX: List[Any] = [None]
#: Beside it, by the same identity: each member's shape, dtype and the digest
#: of a few thousand of its values (:func:`_sample_key`).
_NPZ_SAMPLES: List[Any] = [None]
#: How many values of a member :func:`_sample_key` reads, at most.
SAMPLE_ELEMENTS = 4096


def _sample_key(array: np.ndarray, dtype: Optional[np.dtype] = None) -> Tuple[Tuple[int, ...], str, str]:
    """``array``'s shape, ``dtype`` (its own by default) and the digest of
    every so many of its values cast to it.

    A held field matches an archive member only if every value does, so it
    matches at these few first: the checkpoints try each field against the
    archive's members of its shape in each of their dtypes, and casting and
    hashing a whole field for each was most of writing them.
    """
    target = array.dtype if dtype is None else np.dtype(dtype)
    step = max(1, array.size // SAMPLE_ELEMENTS)
    part = np.ascontiguousarray(np.asarray(array).reshape(-1)[::step]).astype(target)
    return array.shape, target.str, _array_digest(part)


def _npz_samples(path: str):
    """The sample keys of the archive :func:`_npz_index` last indexed at
    ``path``, if it is still that file; else None (every member may match)."""
    try:
        stat = os.stat(path)
        identity = (os.path.abspath(path), stat.st_ino, stat.st_size, stat.st_mtime_ns)
    except OSError:
        return None
    held = _NPZ_SAMPLES[0]
    return held[1] if held is not None and held[0] == identity else None


def _npz_index(path: str) -> Dict[Tuple[Tuple[int, ...], str, str], str]:
    try:
        stat = os.stat(path)
        identity = (os.path.abspath(path), stat.st_ino, stat.st_size, stat.st_mtime_ns)
    except OSError:
        identity = None
    held = _NPZ_INDEX[0]
    if identity is not None and held is not None and held[0] == identity:
        return dict(held[1])
    samples: set = set()
    index = _read_npz_index(path, samples)
    if identity is not None and index:
        _NPZ_INDEX[0] = (identity, dict(index))
        _NPZ_SAMPLES[0] = (identity, samples)
    return index


def remember_archive(path: str, arrays: Mapping[str, Any]) -> None:
    """Hold the index :func:`_npz_index` would read back from the archive
    just written at ``path`` from ``arrays``, taken from the arrays instead.

    Both checkpoints of a build index world_data.npz, and reading it back
    inflated every member (a Full world's 650 MB) only to hash them again.
    The index is the same: each member's shape, dtype and digest of its
    bytes, in archive order. Held against the file's identity, so a file
    replaced since is read back as before; an archive whose reading would
    fail (an object member) is left to the reading.
    """
    remember_index(path, archive_index(arrays))


def remember_index(path: str, made) -> None:
    """Hold what :func:`archive_index` made for the archive now at ``path``."""
    try:
        stat = os.stat(path)
        identity = (os.path.abspath(path), stat.st_ino, stat.st_size, stat.st_mtime_ns)
    except OSError:
        return
    index, samples = made
    if index:
        _NPZ_INDEX[0] = (identity, index)
        _NPZ_SAMPLES[0] = (identity, samples)


def archive_index(arrays: Mapping[str, Any]) -> Tuple[dict, set]:
    """An archive's index and samples (:func:`remember_archive`), taken from
    its arrays; both empty for one whose reading would fail."""
    # A few members at a time: an archive's members may be made when read
    # (manifest._MadeWhenRead), and all of them at once were the archive
    # again in memory.
    index: Dict[Tuple[Tuple[int, ...], str, str], str] = {}
    samples: set = set()
    batch: List[Tuple[str, np.ndarray]] = []

    def take(batch):
        for (name, member), digest in zip(batch, _digests([member for _name, member in batch])):
            index[(member.shape, member.dtype.str, digest)] = name
            samples.add(_sample_key(member))
        batch.clear()

    for name, value in arrays.items():
        member = np.asanyarray(value)
        if member.dtype.hasobject:
            return {}, set()
        if member.size >= LIGHT_ELEMENTS:
            batch.append((name, member))
            if len(batch) >= 2 * DIGEST_WORKERS:
                take(batch)
    take(batch)
    return index, samples


def _read_npz_index(path: str, samples: Optional[set] = None) -> Dict[Tuple[Tuple[int, ...], str, str], str]:
    """The archive's index, read back; ``samples``, when given, takes each
    member's :func:`_sample_key`."""
    index: Dict[Tuple[Tuple[int, ...], str, str], str] = {}
    try:
        with np.load(path, allow_pickle=False) as archive:
            for name in archive.files:
                member = archive[name]
                if member.size >= LIGHT_ELEMENTS:
                    index[(member.shape, member.dtype.str, _array_digest(member))] = name
                    if samples is not None:
                        samples.add(_sample_key(member))
    except (OSError, ValueError, zipfile.BadZipFile):
        return {}
    return index


#: zlib's level for a checkpoint archive. A checkpoint is a cache this
#: installation writes at the end of every build and reads back once; at 1
#: a Full world's two (728 MB of members) compress in 5.2 s of one core
#: instead of 8.4 s, and come to 240 MB instead of 236 MB (measured).
COMPRESS_LEVEL = 1


def _stored_digests(stored: Mapping[str, np.ndarray], digests: Mapping[str, str]) -> Dict[str, str]:
    return {name: repr((stored[name].shape, stored[name].dtype.str, digest))
            for name, digest in digests.items()}


def _buffer_specs(buffers: List[np.ndarray], index, samples, *, signed: bool = False
                  ) -> Tuple[List[Dict[str, Any]], Dict[str, np.ndarray]]:
    """Where each array of a checkpoint is kept: the archive's member that
    holds it exactly (``signed``: with the digest it is checked by when read,
    for an archive written again by every rebuild that starts at the
    peoples), or a member of its own. Returns the record and those members."""
    candidates: Dict[Tuple[int, ...], List[str]] = {}
    for (shape, dtype, _digest), _name in index.items():
        candidates.setdefault(shape, [])
        if dtype not in candidates[shape]:
            candidates[shape].append(dtype)
    specs: List[Dict[str, Any]] = []
    stored: Dict[str, np.ndarray] = {}
    for number, array in enumerate(buffers):
        spec: Dict[str, Any] = {"dtype": array.dtype.str, "shape": list(array.shape)}
        for dtype in candidates.get(array.shape, []):
            target = np.dtype(dtype)
            if target.kind != array.dtype.kind and not (target.kind == "f" and array.dtype.kind == "f"):
                continue
            if samples is not None and _sample_key(array, target) not in samples:
                continue
            converted = array.astype(target)
            digest = _array_digest(converted)
            name = index.get((array.shape, target.str, digest))
            if name is not None and np.array_equal(converted.astype(array.dtype), array, equal_nan=True):
                spec["archive"] = name
                if signed:
                    spec["digest"] = digest
                break
        if "archive" not in spec:
            member = f"arrays/{number:04d}.npy"
            stored[member] = _compact(np.ascontiguousarray(array))
            spec["member"] = member
        specs.append(spec)
    return specs, stored


def _kept_buffers(held: Capture, out_dir: str, *, signed: bool = False):
    """:func:`_buffer_specs` against the saved archive, with the digests and
    compressed members :func:`pack` made, or None and none.

    The caller has just found the arrays to be the ones captured, so what
    was made of them then is what would be made of them now."""
    npz_path = os.path.join(out_dir, "world_data.npz")
    index = _npz_index(npz_path) if os.path.isfile(npz_path) else {}
    packed, held.packed = held.packed, None
    if packed is not None and packed.index == index:
        stored = {spec["member"]: _compact(np.ascontiguousarray(array))
                  for spec, array in zip(packed.specs, held.buffers) if "member" in spec}
        return packed.specs, stored, packed.digests, packed.streams
    samples = _npz_samples(npz_path) if index else None
    return *_buffer_specs(held.buffers, index, samples, signed=signed), None, {}


#: The arrays :func:`pack` may keep compressed beside a build, raw.
PACK_BYTES = 512 * 1024 ** 2


def pack(held: Optional[Capture], made, *, signed: bool = False) -> None:
    """Look a checkpoint's arrays up in the archive about to be saved
    (``made``: its :func:`archive_index`) and compress the ones it does not
    hold, before either is written.

    The arrays are final when they are captured; the checkpoint itself waits
    for the finished summary, and the author would wait for it to compress.
    ``signed`` as :func:`_buffer_specs` takes it.
    """
    import zlib
    if held is None or not made or not made[0]:
        return
    if sum(array.nbytes for array in held.buffers) > PACK_BYTES:
        return
    from .generation_performance import SidePool
    index, samples = made
    specs, stored = _buffer_specs(held.buffers, index, samples, signed=signed)

    def stream(array):
        payload = io.BytesIO()
        np.save(payload, array, allow_pickle=False)
        # The compressor zipfile makes for a member (_get_compressor).
        press = zlib.compressobj(COMPRESS_LEVEL, zlib.DEFLATED, -15)
        return press.compress(payload.getbuffer()) + press.flush()

    with SidePool(max_workers=DIGEST_WORKERS, thread_name_prefix="checkpoint-pack") as pool:
        streams = dict(zip(stored, pool.map(stream, stored.values())))
    held.packed = Packed(index, specs, dict(zip(stored, _digests(list(stored.values())))), streams)


def _zip_members(meta: Mapping[str, Any], state: bytes, stored: Mapping[str, np.ndarray],
                 previous=None, stored_digests=None, streams=None) -> bytes:
    """A checkpoint archive: its record, its state and its stored arrays.

    Byte for byte the archive writing them member by member makes, the
    members compressed side by side (world/manifest.write_deflated): a Full
    world's ground is 600 MB of arrays, about seven seconds on one core.
    ``streams`` are members compressed already (:func:`pack`).
    """
    from .manifest import _Recorded, write_deflated

    previous_members = {}
    if previous is not None:
        try:
            old = json.loads(previous.read("meta.json"))
            if old.get("stored_codec") == [np.__version__, COMPRESS_LEVEL]:
                verified = old.get("stored_digests", {})
                if isinstance(verified, dict):
                    previous_members = {digest: member for member, digest in verified.items()
                                        if isinstance(digest, str)}
        except (OSError, KeyError, ValueError, AttributeError, zipfile.BadZipFile):
            pass
    digests = stored_digests or {}

    def payloads():
        yield "meta.json", json.dumps(meta, default=str).encode("utf-8")
        yield "state.pickle", state
        for member, array in stored.items():
            payload = io.BytesIO()
            np.save(payload, array, allow_pickle=False)
            yield member, payload.getvalue()

    def members(archive):
        for name, data in payloads():
            compressed = (streams or {}).get(name)
            old_name = previous_members.get(digests.get(name)) if compressed is None else None
            if old_name:
                compressed = _compressed_member(previous, old_name, len(data))
            fill = (_Recorded.verified(data, compressed) if compressed is not None
                    else lambda sink, data=data: sink.write(data))
            yield (lambda name=name, data=data: _open_member(archive, name, len(data)), fill)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=COMPRESS_LEVEL) as archive:
        write_deflated(archive, members(archive))
    return buffer.getvalue()


def _compressed_member(archive, name, size):
    """Read one deflated member from the already authenticated terrain cache."""
    import struct
    try:
        info = archive.getinfo(name)
        if info.compress_type != zipfile.ZIP_DEFLATED or info.file_size != size or info.flag_bits & 1:
            return None
        source = archive.fp
        source.seek(info.header_offset)
        header = struct.unpack("<4s5H3I2H", source.read(30))
        if header[0] != b"PK\x03\x04":
            return None
        source.seek(header[-2] + header[-1], os.SEEK_CUR)
        data = source.read(info.compress_size)
        return data if len(data) == info.compress_size else None
    except (AttributeError, KeyError, OSError, struct.error):
        return None


def _open_member(archive: zipfile.ZipFile, name: str, size: int):
    """The write handle ``archive.writestr(name, data)`` writes a member of
    ``size`` bytes through."""
    info = zipfile.ZipInfo(name)._for_archive(archive)
    info.file_size = size
    return archive.open(info, mode="w")


def _compact(array: np.ndarray) -> np.ndarray:
    """The smallest dtype that holds an array exactly."""
    if array.dtype == np.float64:
        small = array.astype(np.float32)
        if np.array_equal(small.astype(np.float64), array, equal_nan=True):
            return small
        return array
    if array.dtype.kind in "iu" and array.size:
        low, high = int(array.min()), int(array.max())
        for dtype in (np.int8, np.int16, np.int32):
            info = np.iinfo(dtype)
            if info.min <= low and high <= info.max:
                return array.astype(dtype)
    return array


def save(ctx: SimpleNamespace, sim: SimpleNamespace, held: Capture, step=None, *,
         cleared: bool = False) -> Optional[str]:
    """Write the checkpoint for the next rebuild, or say why there is none.

    ``cleared``: the old checkpoint is already gone (:func:`save_both`)."""
    out_dir = ctx.out_dir
    if not cleared:
        discard(out_dir, keep_terrain=True)
    if _digests(held.buffers) != list(held.digests):
        return "a field of the simulated world changed after the simulation"
    components, decided, reason = _fixed_point(ctx, sim, held)
    ctx.saved_head = components
    if components is None:
        return reason
    specs, stored, digests, streams = _kept_buffers(held, out_dir)
    meta = {
        "schema_version": SCHEMA_VERSION,
        "key": _key(components),
        "components": components,
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "buffers": specs,
        "outputs": _output_stats(out_dir),
        "decided": decided,
    }
    data = _zip_members(meta, held.state, stored, streams=streams)
    secret = _secret(create=True)
    folder = cache_dir(out_dir)
    os.makedirs(folder, exist_ok=True)
    for name, payload in ((DATA_NAME, data), (SIGNATURE_NAME, _sign(secret, data).encode("ascii"))):
        atomic_write_bytes(os.path.join(folder, name), payload)
    return None


# ---------------------------------------------------------------------------
# Resuming
# ---------------------------------------------------------------------------

_ALLOWED_BUILTINS = frozenset({"set", "frozenset", "slice", "range", "complex", "bytearray", "object"})
_ALLOWED_GLOBALS = frozenset({
    ("types", "SimpleNamespace"),
    ("copyreg", "_reconstructor"), ("copyreg", "__newobj__"),
    ("collections", "OrderedDict"), ("collections", "defaultdict"),
    ("collections", "deque"), ("collections", "Counter"),
    ("world.stage_checkpoint", "_restore_stage"),
    ("world.stage_checkpoint", "_keys_only"),
    ("world.stage_checkpoint", "_part_mapping"),
})


class _Unpickler(pickle.Unpickler):
    def __init__(self, file, ctx: SimpleNamespace, buffers: Iterable[Any]):
        super().__init__(file, buffers=buffers)
        self.ctx = ctx

    def persistent_load(self, pid):
        if pid == "grid":
            return self.ctx.grid
        if pid == "cfg":
            return self.ctx.cfg
        if pid == "story_cfg":
            return self.ctx.story_cfg
        if pid == "none":
            return None
        raise pickle.UnpicklingError(f"unknown reference {pid!r}")

    def find_class(self, module, name):
        if module == "builtins" and name in _ALLOWED_BUILTINS:
            return super().find_class(module, name)
        if (module, name) in _ALLOWED_GLOBALS:
            return super().find_class(module, name)
        if module == "numpy" or module.startswith(("numpy.", "numpy._core.", "numpy.core.")):
            found = super().find_class(module, name)
            if isinstance(found, type) or name.startswith("__pyx_unpickle_") or name in {
                    "_reconstruct", "_frombuffer", "scalar", "__generator_ctor",
                    "__bit_generator_ctor", "__randomstate_ctor"}:
                return found
        if module == "world" or module.startswith("world."):
            found = super().find_class(module, name)
            if isinstance(found, type):
                return found
        raise pickle.UnpicklingError(f"a checkpoint does not hold {module}.{name}")


def _read(out_dir: str, data_name: str = DATA_NAME,
          signature_name: str = SIGNATURE_NAME) -> Tuple[Optional[zipfile.ZipFile], str]:
    folder = cache_dir(out_dir)
    try:
        with open(os.path.join(folder, data_name), "rb") as handle:
            data = handle.read()
        with open(os.path.join(folder, signature_name), "rb") as handle:
            signature = handle.read().decode("ascii", "replace").strip()
    except OSError:
        return None, "there is no saved simulation"
    secret = _secret(create=False)
    if secret is None or not hmac.compare_digest(_sign(secret, data), signature):
        return None, "the saved simulation was not written by this installation"
    try:
        return zipfile.ZipFile(io.BytesIO(data)), ""
    except zipfile.BadZipFile:
        return None, "the saved simulation is damaged"


#: How a changed input is named in the rebuild's log.
_REASONS = {
    "code": "CartoVox itself changed", "seed": "the seed changed",
    "name_continuity": "this rebuild keeps names differently",
    "config": "a setting changed", "edits": "an edit other than a story pin changed",
    "protection": "the preserved terrain changed",
    "files": "the world brief's climate zones or the realm roster changed",
    "referenced": "a file the settings name changed",
    "continuity": "towns moved since the last rebuild",
    "frame": "the map seam changed", "schema": "the saved simulation is from an older CartoVox",
}


def _open(ctx: SimpleNamespace) -> Tuple[Optional[zipfile.ZipFile], Dict[str, Any], str]:
    """The signed checkpoint and its record, if it answers this rebuild."""
    archive, reason = _read(ctx.out_dir)
    if archive is None:
        return None, {}, reason
    try:
        meta = json.loads(archive.read("meta.json"))
    except (KeyError, ValueError):
        archive.close()
        return None, {}, "the saved simulation is damaged"
    if meta.get("schema_version") != SCHEMA_VERSION:
        archive.close()
        return None, {}, _REASONS["schema"]
    components = head_inputs(ctx)
    if _key(components) != meta.get("key"):
        archive.close()
        changed = _changed(meta.get("components") or {}, components)
        return None, {}, "; ".join(_REASONS.get(key, key) for key in changed) or "the world changed"
    if _output_stats(ctx.out_dir) != meta.get("outputs"):
        archive.close()
        return None, {}, "a map or report of the simulation changed on disk"
    return archive, meta, ""


def ready(ctx: SimpleNamespace) -> Tuple[bool, str]:
    """Whether this rebuild would start at the names, and if not, why."""
    archive, _meta, reason = _open(ctx)
    if archive is None:
        return False, reason
    archive.close()
    return True, ""


def would_resume(world_dir: str, overrides: Mapping[str, Any]) -> Tuple[bool, str]:
    """Whether an ordinary rebuild with these edits would start at the names.

    ``overrides`` are the edits the rebuild would apply, stored and pending
    together. Answers the way :func:`world.override.resimulate_with_overrides`
    would decide it, for the rebuild plan and review.
    """
    from .manager import saved_world_seed
    if saved_world_seed(world_dir) is None:
        return False, "the world does not record its seed"
    if not os.path.isfile(os.path.join(cache_dir(world_dir), DATA_NAME)):
        return False, "there is no saved simulation"
    try:
        return ready(_planning_ctx(world_dir, overrides))
    except Exception as exc:  # noqa: BLE001 - a price is never worth an error page
        return False, f"the world could not be read ({type(exc).__name__})"


def would_resume_terrain(world_dir: str, overrides: Mapping[str, Any],
                         settings: Optional[Mapping[str, Any]] = None) -> Tuple[bool, str]:
    """Whether a rebuild with these edits and settings would start at the peoples.

    Answered the way :func:`world.override.resimulate_with_overrides` decides
    it, for pricing a Peoples change or a drawn realm before it runs.
    """
    from .manager import saved_world_seed
    if saved_world_seed(world_dir) is None:
        return False, "the world does not record its seed"
    if not os.path.isfile(os.path.join(cache_dir(world_dir), TERRAIN_DATA_NAME)):
        return False, "there is no saved ground"
    try:
        archive, _meta, reason = _open_terrain(_planning_ctx(world_dir, overrides, settings))
    except Exception as exc:  # noqa: BLE001 - a price is never worth an error page
        return False, f"the world could not be read ({type(exc).__name__})"
    if archive is None:
        return False, reason
    archive.close()
    return True, ""


def _planning_ctx(world_dir: str, overrides: Mapping[str, Any],
                  settings: Optional[Mapping[str, Any]] = None) -> Optional[SimpleNamespace]:
    """The rebuild context a plan is priced against, without running anything.

    ``settings`` are changes to the world's saved settings the rebuild would
    make first (a Peoples choice made on a saved world, say).
    """
    from . import name_continuity as continuity
    from .edit_schema import enabled_operations, normalise_overrides
    from .generation_policy import story_config
    from .manager import saved_world_seed
    from .manifest import read_json
    from .override import _resolved_config_for_world
    from .region_briefs import terrain_operations
    from .sphere import Grid
    from .terrain_protection import TerrainProtection

    seed = saved_world_seed(world_dir)
    if seed is None:
        return None
    cfg = _resolved_config_for_world(world_dir, seed, "balanced", {})
    overrides = normalise_overrides(dict(overrides or {}))
    operations = list(overrides.get("elevation_nudges", [])) + [
        op for op in terrain_operations(overrides.get("region_briefs", []))
        if op.get("mode") == "protect"]
    protection = None
    if any(op.get("mode") == "protect" and op.get("protection_scope") == "terrain"
           for op in enabled_operations(operations)):
        protection = TerrainProtection.from_world(
            Grid(cfg.width, cfg.height, cfg.radius_km), world_dir, operations)
    if settings:
        cfg = dataclasses.replace(cfg, **dict(settings))
    return SimpleNamespace(
        seed=seed, out_dir=world_dir, cfg=cfg, overrides_data=overrides,
        terrain_protection=protection, name_continuity=True,
        names_before=continuity.previous(world_dir),
        previous_summary=read_json(os.path.join(world_dir, "world_summary.json"), {}) or {},
        story_seed=int(story_config(cfg).seed))


def peoples_price(world_dir: str, settings: Optional[Mapping[str, Any]] = None,
                  overrides: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What a rebuild that changes only the peoples would cost this world.

    ``starts_at`` is ``"peoples"`` when the saved ground answers it and
    ``"tectonics"`` otherwise; ``seconds`` is read from the world's own last
    build, without the phases the saved ground skips when it is used.
    """
    from .manifest import read_json
    if overrides is None:
        from .override import get_world_overrides
        overrides = get_world_overrides(world_dir)
    resumes, reason = would_resume_terrain(world_dir, overrides, settings)
    timings = (read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}).get(
        "build_timings") or {}
    seconds: Optional[float] = None
    try:
        total = float(timings.get("total_seconds"))
    except (TypeError, ValueError):
        total = None
    if total is not None:
        skipped = sum(float(row.get("seconds") or 0.0) for row in timings.get("phases") or []
                      if isinstance(row, Mapping) and row.get("key") in TERRAIN_SKIPPED_PHASES)
        seconds = max(1.0, total - skipped) if resumes else total
    return {"starts_at": "peoples" if resumes else "tectonics", "reason": reason,
            "seconds": None if seconds is None else int(round(seconds))}


def names_price(world_dir: str, settings: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What a rebuild that changes only naming settings would cost this world.

    ``starts_at`` is ``"names"`` when the saved simulation answers it (a
    language-family change always should: PUBLISH_ONLY_FIELDS) and
    ``"tectonics"`` otherwise, with the reason.
    """
    from .manager import saved_world_seed
    from .manifest import read_json
    from .override import get_world_overrides
    resumes, reason = False, "there is no saved simulation"
    if saved_world_seed(world_dir) is None:
        reason = "the world does not record its seed"
    elif os.path.isfile(os.path.join(cache_dir(world_dir), DATA_NAME)):
        try:
            ctx = _planning_ctx(world_dir, get_world_overrides(world_dir), settings)
            resumes, reason = ready(ctx) if ctx is not None else (False, "no seed")
        except Exception as exc:  # noqa: BLE001 - a price is never worth an error page
            resumes, reason = False, f"the world could not be read ({type(exc).__name__})"
    timings = (read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}).get(
        "build_timings") or {}
    try:
        total: Optional[float] = float(timings.get("total_seconds"))
    except (TypeError, ValueError):
        total = None
    seconds = None
    if total is not None:
        skipped = sum(float(row.get("seconds") or 0.0) for row in timings.get("phases") or []
                      if isinstance(row, Mapping) and row.get("key") in SKIPPED_PHASES)
        seconds = max(1.0, total - skipped) if resumes else total
    return {"starts_at": "names" if resumes else "tectonics", "reason": reason,
            "seconds": None if seconds is None else int(round(seconds))}


def resume(ctx: SimpleNamespace) -> Tuple[Optional[SimpleNamespace], str]:
    """The saved simulated world, when nothing it depends on has changed.

    Anything unexpected while reading it means the rebuild simulates in full:
    a cache must never be what fails a rebuild.
    """
    try:
        return _resume(ctx)
    except Exception as exc:  # noqa: BLE001 - see above
        return None, f"the saved simulation could not be read ({type(exc).__name__})"


def _resume(ctx: SimpleNamespace) -> Tuple[Optional[SimpleNamespace], str]:
    archive, meta, reason = _open(ctx)
    if archive is None:
        return None, reason
    with archive:
        buffers: List[np.ndarray] = []
        npz_path = os.path.join(ctx.out_dir, "world_data.npz")
        try:
            with np.load(npz_path, allow_pickle=False) as saved:
                for spec in meta.get("buffers") or []:
                    if "archive" in spec:
                        array = saved[spec["archive"]]
                    else:
                        array = np.load(io.BytesIO(archive.read(spec["member"])), allow_pickle=False)
                    array = np.ascontiguousarray(array.astype(np.dtype(spec["dtype"])))
                    if list(array.shape) != list(spec["shape"]):
                        return None, "the saved simulation does not match the archive"
                    buffers.append(array)
            state = _Unpickler(io.BytesIO(archive.read("state.pickle")), ctx, buffers).load()
        except Exception as exc:  # noqa: BLE001 - a cache must never fail a rebuild
            return None, f"the saved simulation could not be read ({type(exc).__name__})"
    decided = meta.get("decided") or {}
    sim = SimpleNamespace(**state)
    sim.resumed = True
    sim.frame_record = decided.get("frame_record")
    sim.settlement_order = decided.get("settlement_order")
    sim.continuing = bool(decided.get("continuing", sim.continuing))
    return sim, ""


# ---------------------------------------------------------------------------
# The ground: a rebuild that changes only the peoples starts at the peoples
# ---------------------------------------------------------------------------
#
# Choosing "only the realms and places I make", drawing a border or clearing
# the generated realms changes who lives on the world, not the world. The
# rebuild still ran tectonics, climate and hydrology again, which is most of
# its time. At the end of every full rebuild the ground is therefore kept a
# second time, as it stood just before the first hearth was chosen, keyed by
# everything the ground reads and nothing the peoples do. A rebuild whose
# only changes are the Peoples settings, the realm roster, the towns and
# borders drawn on the canvas, or the settlement, road, realm and place-of-
# power edits reads it back and starts at the civilisation phase.

#: Pipeline phases a rebuild that starts at the peoples does not run.
TERRAIN_SKIPPED_PHASES = ("tectonics", "sculpt", "climate", "glaciation",
                          "hydrology", "biomes", "resources")

#: The ground's stage objects, as :func:`world.override._simulate_terrain` names them.
TERRAIN_STAGES = ("tec", "clim", "glacial", "hyd", "surface", "resources")

#: The ground's other values the peoples and the publishing half read.
TERRAIN_WORLD = ("elev", "land", "biome_id", "canopy", "aridity", "soil_water", "ground_surface", "dunes",
                 "domestication", "biogeography", "physiography", "aquifers", "ridge_analysis",
                 "frame_record", "seam_shift", "feature_edit_report", "published")

#: Files the ground writes. A rebuild that starts at the peoples leaves them
#: as they are, so they must still be the ones the saved ground's rebuild wrote.
TERRAIN_OUTPUTS = ("ridge_skeleton.json", "ridge_skeleton.geojson", "terrain_import.json",
                   "tectonic_provenance.json", "orbital_forcing.json",
                   "moisture_provenance.json", "climate_coupling.json")

#: Settings only the peoples read: which places the world invents, how many,
#: where they may stand, and the roads, sea lanes and realms between them.
#: Nothing from tectonics to the crops reads one of them
#: (tests/test_stage_checkpoint_terrain.py proves it by recording every
#: setting the ground reads), so a change to one keeps the saved ground.
CIVILISATION_FIELDS = frozenset({
    "civilisation", "realm_source", "n_cradles", "n_secondary", "n_towns", "settled_landmass_min_km2",
    "cradle_min_separation_km", "town_min_separation_km", "irrigation_gain",
    "w_agriculture", "w_water", "w_coast", "w_terrain", "w_highland", "w_season",
    "w_resources", "use_domestication_hearths",
    "build_roads", "drawn_roads", "road_coarsen", "road_max_link_km", "road_wall_elev_m",
    "build_realms", "realm_reach_km", "wilderness_share", "n_minor_realms",
    "drawn_realm_hold", "pass_min_elev_m", "pass_min_climb_m", "pass_min_separation_km",
    "build_sea_lanes", "drawn_sea_lanes", "port_max_coast_km", "port_share", "sea_lane_max_km",
    "continent_contact",
})

#: Parts of the import recipe only the peoples read: the towns and borders
#: drawn on the canvas, and the town names read off an imported map.
CIVILISATION_RECIPE_PARTS = (("drawn_canvas", "cities"), ("drawn_canvas", "realms"),
                             ("map_labels", "cities"))

#: Parts of the import recipe no build reads: the roads a drawing or a map
#: file brought are the world's applied edits from its first build
#: (world/recipe_roads.py), which every key already holds, and the mark that
#: says so. Handing them over must not read as the recipe changing.
RECIPE_ROAD_PARTS = (("drawn_canvas", "roads"), ("drawn_canvas", "sea_lanes"),
                     ("drawn_canvas", "roads_adopted"),
                     # The mark that its rivers are the world's river lines
                     # now (world/recipe_rivers.py): the edits hold them.
                     ("drawn_canvas", "rivers_adopted"), ("map_rivers", "rivers_adopted"),
                     # Its Exact shape coasts are the world's crisp islands
                     # from its first build (world/recipe_coasts.py).
                     ("drawn_canvas", "exact_coasts"), ("drawn_canvas", "coasts_adopted"))


#: Settings the ground reads only from the climate onward: the planet's
#: water budget and its greenhouse warming. Tectonics, the sculpt edits and
#: the coasts before the first climate solve read neither (tests/
#: test_climate_rebuild.py records every setting read up to the climate), so
#: a change to one alone can keep the saved ground's terrain and solve the
#: climate, water, life and peoples on it again (world/climate_rebuild.py).
#: They have a key component of their own for that reason. So do the lines
#: the biomes draw and an author's own biomes (world/biomes.py
#: biome_lines, world/custom_biomes.py), which only the classifier reads,
#: after the climate.
CLIMATE_ONWARD_FIELDS = frozenset({
    "global_mean_precip_mm", "atmospheric_greenhouse_c",
    "tundra_line_c", "ice_line_c", "boreal_line_c", "tropical_line_c",
    "hot_desert_line_c", "mediterranean_summer_c", "desert_line_share",
    "grassland_line_share", "custom_biomes"})
#: A region world's what-if prevailing wind (world/whatif_wind.py): read
#: only by the climate, so a change to it keeps the terrain too. Keyed in the
#: climate component only when set, so every other world's key is as it was.
REGION_WIND_FIELD = "region_wind"
#: An author's own seasons (world/author_seasons.py): how much of the yearly
#: temperature swing is kept and which part of the year is held. Read only
#: from the climate onward, so a change keeps the terrain; keyed in the
#: climate component only when set, so every other world's key is as it was.
SEASON_FIELDS = {"season_strength": 1.0, "season_hold": "year"}
#: Where a disc world's warm and cold rings fall (world/disc_shape.py
#: ``climate_lat_deg``), with the globe's own belts as defaults: read only
#: from the climate onward too (tests/test_climate_rebuild.py), so a built
#: disc's warmest ring moves on its terrain. They are keyed in the climate
#: component only when moved, and in the terrain's as their defaults, so
#: every other world's key is as it was.
DISC_RING_FIELDS = {"disc_warm_ring_deg": 90.0, "disc_climate_scale": 1.0,
                    "disc_cold_ring_deg": 0.0}
#: Ring fields that came after the terrain key had its ring defaults in it:
#: left out of the terrain's key altogether, so no saved world's key moves.
DISC_RING_UNKEYED = frozenset({"disc_cold_ring_deg"})


def _terrain_config(cfg: Any) -> Dict[str, Any]:
    out = {key: value for key, value in omit_unused_ring_choices(dataclasses.asdict(cfg)).items()
           if key not in PUBLISH_ONLY_FIELDS and key not in CIVILISATION_FIELDS
           and key not in LOCATION_FIELDS and key not in CLIMATE_ONWARD_FIELDS and key not in WILDLIFE_FIELDS
           and key not in DISC_RING_UNKEYED and key != REGION_WIND_FIELD
           and key not in SEASON_FIELDS}
    out.update({key: default for key, default in DISC_RING_FIELDS.items() if key in out})
    # A two-sided disc's settings are keyed only when a world differs from
    # every other world's values (world/disc_faces.py).
    from .disc_shape import without_face_defaults
    return without_face_defaults(out)


def _climate_config(cfg: Any) -> Dict[str, Any]:
    from .custom_biomes import signature_envelopes

    out = {key: getattr(cfg, key) for key in sorted(CLIMATE_ONWARD_FIELDS)}
    if tuple(getattr(cfg, REGION_WIND_FIELD, ()) or ()):
        out[REGION_WIND_FIELD] = list(getattr(cfg, REGION_WIND_FIELD))
    out.update({key: getattr(cfg, key) for key, default in SEASON_FIELDS.items()
                if getattr(cfg, key, default) != default})
    out.update({key: getattr(cfg, key) for key, default in DISC_RING_FIELDS.items()
                if getattr(cfg, key, default) != default})
    signatures = signature_envelopes(cfg)
    if signatures:
        out["signature_envelopes"] = signatures
    return out


def terrain_edits(overrides: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The author edits the ground reads: every one but story pins and the peoples' own."""
    from .edit_plan import feature_stage
    edits = {key: value for key, value in (overrides or {}).items() if key != "custom_pois"}
    removals = edits.get("feature_removals")
    if isinstance(removals, list):
        edits["feature_removals"] = [
            op for op in removals
            if not (isinstance(op, Mapping) and feature_stage(op) in ("civilization", "settlement", "fantasy"))]
    return edits


def _recipe_digest(world_dir: str,
                   parts: Tuple[Tuple[str, str], ...] = CIVILISATION_RECIPE_PARTS
                   + RECIPE_ROAD_PARTS) -> Optional[str]:
    """The import recipe as the ground reads it: without the drawn towns and
    borders (``parts``), and without its roads, which the world's edits hold."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return None
    try:
        recipe = json.loads(raw)
    except ValueError:
        return _digest_bytes(raw)
    if isinstance(recipe, dict):
        for part, key in parts:
            section = recipe.get(part)
            if isinstance(section, dict) and key in section:
                recipe[part] = {name: value for name, value in section.items() if name != key}
    return _digest_bytes(_canonical(recipe).encode())


def _field_default(cls: type, name: str) -> Any:
    for item in dataclasses.fields(cls):
        if item.name == name:
            if item.default is not dataclasses.MISSING:
                return item.default
            if item.default_factory is not dataclasses.MISSING:
                return item.default_factory()
    return dataclasses.MISSING


def _terrain_config_digest(cfg: Any, saved_fields: Optional[Iterable[str]] = None) -> str:
    """The ground's settings as a digest.

    ``saved_fields`` are the settings the saved ground's build knew. A setting
    added since is left out while it stands at its default: the ground was
    made without it, and a new setting's default changes nothing (one that
    did would have moved the ground's epoch, world/build_stamp.py). Set to
    anything else it is part of the digest, and a setting the saved build
    knew that is gone changes the digest too.
    """
    config = _terrain_config(cfg)
    if saved_fields is not None:
        known = set(saved_fields)
        config = {key: value for key, value in config.items()
                  if key in known or value != _field_default(type(cfg), key)}
    return _digest_bytes(_canonical(config).encode())


def terrain_inputs(ctx: SimpleNamespace, *, cfg: Any = None, overrides: Any = None,
                   protection: Any = "ctx", previous_summary: Any = None,
                   saved_fields: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Everything the ground reads, as digests, for one rebuild.

    :func:`head_inputs` without what only the peoples read: the Peoples
    settings, the realm roster, the drawn towns and borders, the peoples'
    edits and where each town stood. ``saved_fields``: the settings the saved
    ground's build knew (:func:`_terrain_config_digest`).
    """
    cfg = ctx.cfg if cfg is None else cfg
    overrides = ctx.overrides_data if overrides is None else overrides
    protection = ctx.terrain_protection if protection == "ctx" else protection
    previous_summary = ctx.previous_summary if previous_summary is None else previous_summary
    from .candidate_build import checkpoint_inputs
    return {
        **checkpoint_inputs(ctx.out_dir),
        "schema": SCHEMA_VERSION,
        "code": _ground_code_fingerprint(getattr(ctx, "grid", None)),
        "seed": int(ctx.seed),
        "config": _terrain_config_digest(cfg, saved_fields),
        "climate": _digest_bytes(_canonical(_climate_config(cfg)).encode()),
        "edits": _digest_bytes(_canonical(terrain_edits(overrides)).encode()),
        "protection": _protection_digest(protection),
        "files": {"world_brief.json": _brief_digest(ctx.out_dir),
                  "terrain_import_recipe.json": _recipe_digest(ctx.out_dir)},
        "referenced": _referenced_files(cfg),
        "frame": _frame_input(previous_summary),
    }


#: Why saved ground made by another build of CartoVox is not read back, as
#: the rebuild review and log say it (world/edit_influence.py).
GROUND_CODE_REASON = "this version of CartoVox makes the ground differently from the one that saved it"

#: How a changed input of the ground is named in the rebuild's log.
_TERRAIN_REASONS = dict(
    _REASONS, code=GROUND_CODE_REASON, edits="a terrain, river, lake or biome edit changed",
    config="a setting the ground reads changed",
    climate="the planet's rainfall or temperature, or a disc's warm ring, changed",
    files="the world brief's climate zones or the import recipe changed")


def capture_terrain(ctx: SimpleNamespace, terrain: SimpleNamespace) -> Capture:
    """Round the ground to the archive's precision, then hold it.

    Called at the boundary, before the first hearth is chosen, by every
    rebuild that simulated the ground: from here on the peoples and the
    publishing half read what a rebuild that starts at the peoples reads.
    """
    from .custom_biomes import SIGNATURE_GROUND_FIELDS

    objects = _stage_objects(SimpleNamespace(**{name: getattr(terrain, name)
                                                for name in TERRAIN_STAGES}))
    kept_whole = {id(obj) for obj in objects} | {id(ctx.grid), id(ctx.cfg), id(ctx.story_cfg)}
    stages = {}
    for obj in objects:
        kept, dropped = _cut(obj, kept_whole, TERRAIN_READ, keys_only=())
        seasons = kept.get("seasons")
        if type(obj).__name__ == "Climate" and isinstance(seasons, Mapping):
            # The publishing half draws the seasons again, from these fields.
            kept["seasons"] = {name: _PartMapping.of(season, SEASON_READ)
                               if isinstance(season, Mapping) else season
                               for name, season in seasons.items()}
        stages[id(obj)] = (obj, kept, dropped)
    from .terrain_updates import retain
    world = {name: getattr(terrain, name) for name in TERRAIN_STAGES + TERRAIN_WORLD}
    world["water_readings"] = retain(terrain)
    world.update({name: getattr(terrain, name) for name in SIGNATURE_GROUND_FIELDS if hasattr(terrain, name)})
    stream = io.BytesIO()
    pickler = _Pickler(stream, ctx, stages, round_floats=True)
    pickler.dump(world)
    return Capture(state=stream.getvalue(), buffers=pickler.buffers,
                   digests=_digests(pickler.buffers),
                   placed_order={}, kept_order={})


def _terrain_outputs(out_dir: str) -> Dict[str, Optional[str]]:
    return {name: _file_digest(os.path.join(out_dir, name)) for name in TERRAIN_OUTPUTS}


def _terrain_fixed_point(ctx: SimpleNamespace, sim: SimpleNamespace) -> Tuple[Optional[Dict[str, Any]], str]:
    """The ground's key for the next rebuild, or why the next one cannot use it."""
    from .override import _resolved_config_for_world, get_world_overrides
    from .terrain_protection import TerrainProtection
    from .region_briefs import terrain_operations
    from .frame import resolve_seam_shift
    from .manifest import read_json

    out_dir = ctx.out_dir
    cfg = _resolved_config_for_world(out_dir, ctx.seed, ctx.preset, {})
    overrides = get_world_overrides(out_dir)
    try:
        protection = TerrainProtection.from_world(
            ctx.grid, out_dir, list(overrides.get("elevation_nudges", []))
            + [op for op in terrain_operations(overrides.get("region_briefs", []))
               if op.get("mode") == "protect"])
    except (OSError, ValueError, KeyError) as exc:
        return None, f"the preserved terrain could not be read back ({exc})"
    summary_after = read_json(os.path.join(out_dir, "world_summary.json"), {}) or {}
    before = terrain_inputs(ctx)
    after = terrain_inputs(ctx, cfg=cfg, overrides=overrides, protection=protection,
                           previous_summary=summary_after)
    changed = [key for key in _changed(before, after) if key != "frame"]
    if changed:
        return None, "the rebuild changed what the ground reads: " + ", ".join(changed)
    shift, _record = resolve_seam_shift(
        ctx.grid, sim.land, cfg, getattr(sim.tec, "intent", None), summary_after.get("frame"),
        terrain_import=bool(str(getattr(cfg, "terrain_heightmap_path", "") or "").strip()))
    if int(shift) != int(sim.seam_shift):
        return None, "the map seam would move"
    return after, ""


def _clear_terrain(folder: str) -> None:
    for name in (TERRAIN_SIGNATURE_NAME, TERRAIN_DATA_NAME):
        try:
            os.unlink(os.path.join(folder, name))
        except FileNotFoundError:
            pass


def save_terrain(ctx: SimpleNamespace, sim: SimpleNamespace, held: Capture, *,
                 cleared: bool = False, previous=None) -> Optional[str]:
    """Write the saved ground for the next rebuild, or say why there is none.

    ``cleared``: the old saved ground is already gone (:func:`save_both`)."""
    out_dir = ctx.out_dir
    folder = cache_dir(out_dir)
    if not cleared:
        _clear_terrain(folder)
    if _digests(held.buffers) != list(held.digests):
        return "a field of the ground changed after the ground was simulated"
    components, reason = _terrain_fixed_point(ctx, sim)
    ctx.saved_ground = components
    if components is None:
        return reason
    specs, stored, digests, streams = _kept_buffers(held, out_dir, signed=True)
    meta = {
        "schema_version": SCHEMA_VERSION,
        "key": _key(components),
        "components": components,
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "buffers": specs,
        "outputs": _terrain_outputs(out_dir),
        # The settings this build knew, so a later one that adds a setting
        # still reads this ground while the setting stands at its default.
        "config_fields": sorted(_terrain_config(ctx.cfg)),
        "made_with": _build_identity(),
    }
    # Sign the exact, compacted member inputs alongside the stored bytes.
    # The next accepted local edit can copy their verified deflate streams.
    if digests is None:
        digests = dict(zip(stored, _digests(list(stored.values()))))
    meta["stored_codec"] = [np.__version__, COMPRESS_LEVEL]
    meta["stored_digests"] = _stored_digests(stored, digests)
    data = _zip_members(meta, held.state, stored, previous, meta["stored_digests"], streams=streams)
    secret = _secret(create=True)
    os.makedirs(folder, exist_ok=True)
    for name, payload in ((TERRAIN_DATA_NAME, data),
                          (TERRAIN_SIGNATURE_NAME, _sign(secret, data).encode("ascii"))):
        atomic_write_bytes(os.path.join(folder, name), payload)
    return None


def save_both(ctx: SimpleNamespace, sim: SimpleNamespace, simulation: Optional[Capture],
              terrain: Optional[Capture]) -> Tuple[Optional[str], Optional[str]]:
    """:func:`save` and :func:`save_terrain` side by side; each result is
    the reason it kept nothing, or None, and an error becomes its reason
    (a cache must never cost a rebuild). Not asked for (None): None.

    The two write different files from the same world, and most of each is
    compressing and hashing, which let go of the interpreter. Everything
    they would race on is done first, on this thread: the old files are
    removed, the signing key made, the world archive indexed.
    """
    jobs = {}
    out_dir = ctx.out_dir
    from .generation_performance import current_limit
    previous = None
    if (terrain is not None and current_limit() > 1
            and getattr(ctx, "local_influence", None) is not None and terrain.packed is None):
        previous, _ = _read(out_dir, TERRAIN_DATA_NAME, TERRAIN_SIGNATURE_NAME)

    def save_ground():
        try:
            if previous is None:
                return save_terrain(ctx, sim, terrain, cleared=True)
            return save_terrain(ctx, sim, terrain, cleared=True, previous=previous)
        finally:
            if previous is not None:
                previous.close()

    if simulation is not None:
        jobs["simulation"] = lambda: save(ctx, sim, simulation, cleared=True)
    if terrain is not None:
        jobs["terrain"] = save_ground
    if not jobs:
        return None, None

    def guarded(job):
        try:
            return job()
        except Exception as exc:  # a cache must never cost a rebuild
            return f"{type(exc).__name__}: {exc}"

    if simulation is not None:
        discard(out_dir, keep_terrain=True)
    if terrain is not None:
        _clear_terrain(cache_dir(out_dir))
    if len(jobs) < 2 or current_limit() <= 1:
        done = {name: guarded(job) for name, job in jobs.items()}
    else:
        try:
            _secret(create=True)
            npz_path = os.path.join(out_dir, "world_data.npz")
            if os.path.isfile(npz_path):
                _npz_index(npz_path)
        except Exception as exc:  # a cache must never cost a rebuild
            if previous is not None:
                previous.close()
            reason = f"{type(exc).__name__}: {exc}"
            return reason, reason
        from concurrent.futures import ThreadPoolExecutor
        from .generation_performance import worker_limit
        limit = current_limit()

        def scoped(job):
            # The run's policy is this thread's; the workers keep it.
            with worker_limit(limit):
                return guarded(job)

        # The writers wait on the hashing and compressing they hand out, which
        # take the build's side slots: in slots of their own, they did all of
        # it themselves, one member after another.
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="checkpoint-save") as pool:
            futures = {name: pool.submit(scoped, job) for name, job in jobs.items()}
            done = {name: future.result() for name, future in futures.items()}
    return done.get("simulation"), done.get("terrain")


def _open_terrain(ctx: SimpleNamespace, *, allowed: Tuple[str, ...] = ()
                  ) -> Tuple[Optional[zipfile.ZipFile], Dict[str, Any], str]:
    """The signed saved ground and its record, if it answers this rebuild.

    ``allowed`` names key components that may differ: ``("climate",)`` opens
    the ground for a rebuild that keeps its terrain and solves the climate on
    it again (:func:`resume_climate_ground`).
    """
    archive, reason = _read(ctx.out_dir, TERRAIN_DATA_NAME, TERRAIN_SIGNATURE_NAME)
    if archive is None:
        return None, {}, reason.replace("saved simulation", "saved ground")
    try:
        meta = json.loads(archive.read("meta.json"))
    except (KeyError, ValueError):
        archive.close()
        return None, {}, "the saved ground is damaged"
    if meta.get("schema_version") != SCHEMA_VERSION:
        archive.close()
        return None, {}, _TERRAIN_REASONS["schema"]
    components = terrain_inputs(ctx, saved_fields=meta.get("config_fields"))
    if _key(components) != meta.get("key"):
        changed = [key for key in _changed(meta.get("components") or {}, components)
                   if key not in allowed]
        if "code" in changed:
            # Another build's ground: that is the reason, said once, not
            # beside the settings a new build reads differently.
            changed = ["code"]
        if changed or not allowed:
            archive.close()
            return None, {}, ("; ".join(_TERRAIN_REASONS.get(key, key) for key in changed)
                              or "the ground changed")
    if _terrain_outputs(ctx.out_dir) != meta.get("outputs"):
        archive.close()
        return None, {}, "a report of the ground changed on disk"
    return archive, meta, ""


def resume_terrain(ctx: SimpleNamespace) -> Tuple[Optional[SimpleNamespace], str]:
    """The saved ground, when nothing it depends on has changed.

    Like :func:`resume`, anything unexpected means the rebuild simulates the
    ground again.
    """
    try:
        return _resume_terrain(ctx)
    except Exception as exc:  # noqa: BLE001 - a cache must never fail a rebuild
        return None, f"the saved ground could not be read ({type(exc).__name__})"


#: Pipeline phases a rebuild that keeps the terrain and solves the climate on
#: it again does not run (world/climate_rebuild.py); its water is routed
#: inside the final climate's phase.
CLIMATE_SKIPPED_PHASES = ("tectonics", "sculpt", "glaciation", "hydrology")


def resume_climate_ground(ctx: SimpleNamespace) -> Tuple[Optional[SimpleNamespace], str]:
    """The saved ground for a rebuild whose only change is the planet's
    rainfall or temperature (:data:`CLIMATE_ONWARD_FIELDS`).

    Its terrain, ice history, coasts and lake outlets are the world's as they
    stand; world/climate_rebuild.py solves the climate and everything read
    off it again. None, with the reason, when anything else changed.
    """
    try:
        return _resume_terrain(ctx, allowed=("climate",))
    except Exception as exc:  # noqa: BLE001 - a cache must never fail a rebuild
        return None, f"the saved ground could not be read ({type(exc).__name__})"


def would_resume_climate(world_dir: str, settings: Mapping[str, Any]) -> Tuple[bool, str]:
    """Whether a rebuild with these climate settings would keep the terrain.

    Answered the way :func:`world.override.resimulate_with_overrides` decides
    it, for the estimate shown before a climate change is applied.
    """
    from .override import get_world_overrides
    if any(key not in CLIMATE_ONWARD_FIELDS and key not in DISC_RING_FIELDS and key not in WILDLIFE_FIELDS
           and key != REGION_WIND_FIELD and key not in SEASON_FIELDS for key in settings or {}):
        return False, "a setting the terrain reads would change"
    if not os.path.isfile(os.path.join(cache_dir(world_dir), TERRAIN_DATA_NAME)):
        return False, "there is no saved ground"
    try:
        ctx = _planning_ctx(world_dir, get_world_overrides(world_dir), settings)
        if ctx is None:
            return False, "the world does not record its seed"
        if str(getattr(ctx.cfg, "terrain_heightmap_path", "") or "").strip():
            return False, "an imported map is simulated again whole"
        archive, _meta, reason = _open_terrain(ctx, allowed=("climate",))
    except Exception as exc:  # noqa: BLE001 - a price is never worth an error page
        return False, f"the world could not be read ({type(exc).__name__})"
    if archive is None:
        return False, reason
    archive.close()
    return True, ""


#: Threads the saved ground's arrays are inflated and checked on: zlib and
#: the hash let go of the interpreter.
READ_WORKERS = 4


def _terrain_buffers(archive: zipfile.ZipFile, specs: List[Mapping[str, Any]],
                     npz_path: str):
    """The saved ground's arrays in order, or the reason the first that
    cannot be taken gives.

    Each is read from the checkpoint or from the world archive as its spec
    says, and checked against it. They are read side by side, each worker
    with its own handles on the two archives (one ``ZipFile`` cannot be
    read from two threads); the first failure in spec order decides, as
    reading them one by one would.
    """
    def read(chunk):
        try:
            return take(chunk)
        except Exception as exc:  # noqa: BLE001 - raised in spec order below
            return [exc]

    def take(chunk):
        out = []
        data = archive.fp.getvalue() if isinstance(archive.fp, io.BytesIO) else None
        own = zipfile.ZipFile(io.BytesIO(data)) if data is not None else archive
        try:
            with np.load(npz_path, allow_pickle=False) as saved:
                for spec in chunk:
                    if "archive" in spec:
                        array = saved[spec["archive"]]
                        if _array_digest(array) != spec.get("digest"):
                            out.append("the numerical archive changed since the ground was saved")
                            return out
                    else:
                        array = np.load(io.BytesIO(own.read(spec["member"])), allow_pickle=False)
                    array = np.ascontiguousarray(array.astype(np.dtype(spec["dtype"])))
                    if list(array.shape) != list(spec["shape"]):
                        out.append("the saved ground does not match the archive")
                        return out
                    out.append(array)
        finally:
            if own is not archive:
                own.close()
        return out

    specs = list(specs)
    from .generation_performance import current_limit
    workers = min(READ_WORKERS, current_limit(), max(1, len(specs)))
    # One handle each on an archive held in memory; a file read through one
    # handle stays on this thread.
    if workers <= 1 or not isinstance(archive.fp, io.BytesIO):
        parts = [read(specs)]
    else:
        from .generation_performance import SidePool
        size = -(-len(specs) // (2 * workers))
        chunks = [specs[start:start + size] for start in range(0, len(specs), size)]
        with SidePool(max_workers=workers, thread_name_prefix="checkpoint-read") as pool:
            parts = list(pool.map(read, chunks))
    buffers: List[np.ndarray] = []
    for part in parts:
        for item in part:
            if isinstance(item, str):
                return item
            if isinstance(item, Exception):
                raise item
            buffers.append(item)
    return buffers


def reuse_frame(ctx, ground):
    """Reproduce this rebuild's seam decision, even on first use after generation."""
    from .frame import resolve_seam_shift
    shift, ground.frame_record = resolve_seam_shift(
        ctx.grid, ground.land, ctx.cfg, getattr(ground.tec, "intent", None),
        ctx.previous_summary.get("frame"), terrain_import=bool(ctx.cfg.terrain_heightmap_path))
    if shift != ground.seam_shift:
        raise CheckpointMiss("map seam")


def _resume_terrain(ctx: SimpleNamespace, *, allowed: Tuple[str, ...] = ()
                    ) -> Tuple[Optional[SimpleNamespace], str]:
    archive, meta, reason = _open_terrain(ctx, allowed=allowed)
    if archive is None:
        return None, reason
    with archive:
        npz_path = os.path.join(ctx.out_dir, "world_data.npz")
        try:
            buffers = _terrain_buffers(archive, meta.get("buffers") or [], npz_path)
            if isinstance(buffers, str):
                return None, buffers
            state = _Unpickler(io.BytesIO(archive.read("state.pickle")), ctx, buffers).load()
        except Exception as exc:  # noqa: BLE001 - a cache must never fail a rebuild
            return None, f"the saved ground could not be read ({type(exc).__name__})"
    terrain = SimpleNamespace(**state)
    try:
        reuse_frame(ctx, terrain)
    except CheckpointMiss as exc:
        return None, f"the saved ground did not hold {exc}"
    terrain.resumed = True
    terrain.kept = None
    # Saved by another build on the same ground epoch: its stage objects may
    # lack what this build's code reads of them (world/override.py then
    # rebuilds the whole world rather than fail).
    terrain.other_build = meta.get("made_with") != _build_identity()
    return terrain, ""


# ---------------------------------------------------------------------------
# Atlas plates a story edit does not reach
# ---------------------------------------------------------------------------
#
# A resumed rebuild draws the names, lore and maps again, and the atlas plates
# are most of that time (about 190 s of a Full build with its atlas on the
# development Mac). A plate is drawn from the simulated world, which a resumed
# rebuild shares with the one before, and from the story: every name, and the
# places of power inside its window (the only ones its labels and key read;
# the world sheet leaves out small ones, and a story pin is small). So a plate
# whose story is what it was, drawn to the same plan by the same code, would
# come out as it is. Its fingerprint says so; the record lives beside the
# checkpoint and goes when the simulation changes.

def _power_cell(grid: Any, region: Mapping[str, Any]) -> Optional[Tuple[int, int]]:
    try:
        latitude, longitude = float(region["lat"]), float(region["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    row = int(np.clip((90 - latitude) / 180 * grid.h, 0, grid.h - 1))
    col = int(np.clip((longitude + 180) / 360 * grid.w, 0, grid.w - 1))
    return row, col


def plate_fingerprint(plate: Mapping[str, Any], grid: Any, names: Mapping[str, Any],
                      fantasy: Any) -> str:
    """Everything story-side one plate is drawn from, as a digest."""
    from . import atlas
    from .atlas_stages import window_of
    # Counted on past the date line, as the plate itself is drawn.
    window = window_of(grid, atlas.plate_window(grid, plate.get("region")))
    powers = (names or {}).get("powers") or {}
    inside = []
    for index, region in enumerate(getattr(fantasy, "regions", None) or [], 1):
        cell = _power_cell(grid, region) if isinstance(region, Mapping) else None
        if cell is None or not window.contains(cell[0], cell[1]):
            continue
        # The world sheet letters only large places of power, and a place
        # enters any sheet's key only with a magical class; a small story pin
        # is neither, so the world sheet does not read it.
        classless = not int(region.get("fantasy_id", region.get("id", 0)) or 0)
        if (plate.get("mode") == "world" and classless
                and float(region.get("area_km2", 0.0) or 0.0) < atlas.WORLD_POWER_MIN_AREA_KM2):
            continue
        inside.append([index, powers.get(f"P{index}"), region])
    return _digest_bytes(_canonical({
        "code": _grid_code_fingerprint(grid),
        "plate": plate,
        "names": {key: value for key, value in (names or {}).items() if key != "powers"},
        "powers": inside,
    }).encode())


def plate_plan(plate: Mapping[str, Any], grid: Any, cfg: Any) -> List[int]:
    """The size and supersampling a plate would be drawn at now.

    With the memory guard on it depends on the memory free at the moment, so
    a plate drawn to another plan would not come out the same and is drawn
    again rather than kept.
    """
    from . import atlas
    r0, r1, c0, c1 = atlas.plate_window(grid, plate.get("region"))
    plan = atlas._preflight(cfg, int(plate["width_px"]), r1 - r0, c1 - c0,
                            report=lambda _plan: None, source_shape=(grid.h, grid.w))
    return plan_row(plan)


def plan_row(plan: Any) -> List[int]:
    return [int(plan.width_px), int(plan.height_px), int(plan.supersample)]


# ---------------------------------------------------------------------------
# Atlas plates a local rebuild does not reach
# ---------------------------------------------------------------------------
#
# A local rebuild (world/local_rebuild.py) changes the world inside the area
# around an edit and holds the rest, so a plate framed away from it would be
# drawn again to the same file. Two things must hold before one is kept: its
# frame, widened by a margin for the ink and lettering at its edge, misses
# that area; and everything the plate is drawn from inside the widened frame
# is what it was when the plate was drawn (:func:`plate_reach_digest`). The
# second catches what a local rebuild may still change beyond the area: a
# realm redrawn whole, a town that took another realm's land, a road routed
# again.

#: A plate's frame is widened by this share of its longer side, and by at
#: least ``PLATE_REACH_MIN_CELLS``, before it is compared with the edit.
PLATE_REACH_SHARE = 0.10
PLATE_REACH_MIN_CELLS = 6


def plate_reach(plate: Mapping[str, Any], grid: Any) -> np.ndarray:
    """The cells a plate reads: its frame and the margin round it, as a mask."""
    from . import atlas
    r0, r1, c0, c1 = atlas.plate_window(grid, plate.get("region"))
    margin = max(PLATE_REACH_MIN_CELLS,
                 int(np.ceil(PLATE_REACH_SHARE * max(r1 - r0, c1 - c0))))
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    rows = slice(max(0, r0 - margin), min(grid.h, r1 + margin))
    if c1 - c0 + 2 * margin >= grid.w:
        mask[rows] = True
    else:
        mask[rows, np.arange(c0 - margin, c1 + margin) % grid.w] = True
    return mask


def _feed(digest: Any, value: Any) -> None:
    """Every value in full (``_canonical`` would shorten a long array)."""
    if isinstance(value, np.ndarray):
        array = np.ascontiguousarray(value)
        digest.update(f"a{array.dtype.str}{array.shape}".encode())
        digest.update(array.tobytes())
    elif isinstance(value, Mapping):
        digest.update(f"m{len(value)}".encode())
        for key in sorted(value, key=str):
            digest.update(repr(str(key)).encode())
            _feed(digest, value[key])
    elif isinstance(value, (list, tuple)):
        digest.update(f"l{len(value)}".encode())
        for item in value:
            _feed(digest, item)
    elif isinstance(value, np.generic):
        digest.update(repr(value.item()).encode())
    else:
        digest.update(repr(value).encode())


def _cells_in(path: Any, reach: np.ndarray) -> Optional[np.ndarray]:
    """``path`` as ``(row, col)`` rows, when any of them lies in ``reach``."""
    try:
        cells = np.asarray(path, dtype=np.int64).reshape(-1, 2)
    except (TypeError, ValueError):
        return None
    if not len(cells):
        return None
    rows = np.clip(cells[:, 0], 0, reach.shape[0] - 1)
    return cells if reach[rows, cells[:, 1] % reach.shape[1]].any() else None


def _courses_in(hydro: Any, order: Any, reach: np.ndarray) -> List[int]:
    """The numbers of the river courses that touch ``reach``, each by the
    number it is named under now (world/river_courses.py
    ``numbered_courses``, with the kept ``feature_order``)."""
    from .river_courses import course_stretches, numbered_courses
    numbers = []
    for number, course in numbered_courses(hydro, order):
        cells = [np.asarray(path, dtype=np.int64).reshape(-1) for path in course_stretches(hydro, course)]
        cells = np.concatenate(cells) if cells else np.zeros(0, dtype=np.int64)
        if cells.size and reach.ravel()[np.clip(cells, 0, reach.size - 1)].any():
            numbers.append(int(number))
    return numbers


def _site_cell(site: Any) -> Optional[List[int]]:
    """A named site's ``[row, col]``, or None."""
    try:
        return [int(site["row"]), int(site["col"])]
    except (KeyError, TypeError, ValueError):
        return None


#: What a plate draws from a river reach (world/atlas_stages.py, the
#: hydrography stage, and world/river_display.py). The hydraulic figures a
#: reach also carries (peak and low flow, bankfull size, bed, permanence)
#: are not drawn, nor are the numbers of reaches, lakes and courses, which
#: are places in the world's lists that an edit anywhere renumbers.
_REACH_DRAWN = ("path", "geometry_xy", "lake_crossing_xy", "stream_order", "drainage_km2",
                "mean_discharge_m3s", "ends_in_sea", "basin_km2", "path_drainage_km2")
#: What a plate draws from a delta (the same stage); not its number among
#: the world's fans, which a local rebuild that builds one fewer moves.
_DELTA_DRAWN = ("row", "col", "dy", "dx", "reach_km", "drainage_km2", "built")


def plate_story_digest(names: Mapping[str, Any], keys: Mapping[str, Any],
                       title: Any = None) -> str:
    """The names one plate letters, as a digest: its title, the realms,
    towns, rivers and places of power ``keys`` (:func:`plate_reach_record`)
    finds on it, the lakes and seas named at a cell inside it, and the
    world's, continents' and ranges' names whole.

    Read from the names alone, so a redraw of the labels (Refresh atlas
    labels, world/deferred_atlas.py) can say what its plates now letter
    without the simulation (:func:`restamp_plates`).
    """
    names = names or {}
    keys = keys or {}
    present = set(keys.get("realms") or [])
    towns = set(keys.get("towns") or [])
    sites = {tuple(cell) for cell in keys.get("sites") or []}

    def inside(site: Any) -> bool:
        cell = _site_cell(site) if isinstance(site, Mapping) else None
        return cell is not None and tuple(cell) in sites

    named = names.get("rivers") or {}
    far = names.get("rivers_far") or {}
    powers = names.get("powers") or {}
    # Only the kinds of name a plate letters; a lake's number is the
    # routing's label, renumbered by any rebuild, and its drawing is cropped.
    story = {
        "title": title,
        "realms": {key: value for key, value in (names.get("realms") or {}).items()
                   if str(key)[1:].isdigit() and int(str(key)[1:]) - 1 in present},
        "cities": {key: value for key, value in (names.get("cities") or {}).items()
                   if key in towns},
        "lakes": [{key: value for key, value in site.items() if key != "lake_id"}
                  for site in names.get("lake_sites") or [] if inside(site)],
        # A sea or bay is lettered only on a plate its named cell is on
        # (world/atlas.py, open water). Fed whole, a gulf beside an edit
        # that grew a few square kilometres reached every plate.
        **{kind: [site for site in names.get(kind) or [] if inside(site)]
           for kind in ("ocean_sites", "water_sites")},
        **{kind: names.get(kind) for kind in ("world", "continents", "ranges")},
        # A river's name only where the plate can letter it: the courses that
        # touch it, by the number each is named under now. Fed whole, the
        # renumbering a local rebuild makes round its edit (two ranks
        # swapped, a lake's order) reached every plate, and no plate was
        # ever kept: a small sculpt redrew the whole atlas. A course with no
        # name letters nothing: it is drawn from the reaches and fields, and
        # its number moves with every course numbered after the named ones.
        # The names it letters, not the numbers they are kept under: a
        # rebuild that adds a river or re-sites a place of power elsewhere
        # renumbers those after it.
        "rivers": sorted([named.get(f"R{number}") or "", far.get(f"R{number}") or ""]
                         for number in keys.get("rivers") or []
                         if named.get(f"R{number}") or far.get(f"R{number}")),
        "powers": sorted(str(powers.get(f"P{index}") or "") for index in keys.get("powers") or []),
        # Which measured rank each continent and range number names
        # (world/atlas.py); the deserts' order is not lettered on a plate.
        "feature_order": {bucket: order for bucket, order in (names.get("feature_order") or {}).items()
                          if bucket in ("continents", "ranges")},
    }
    digest = hashlib.sha256()
    _feed(digest, story)
    return digest.hexdigest()


def _reach_of(ground: str, story: str) -> str:
    return hashlib.sha256(f"{ground}:{story}".encode()).hexdigest()


def plate_reach_record(plate: Mapping[str, Any], grid: Any, cfg: Any, sim: Any,
                       names: Mapping[str, Any], shown_lakes: Any) -> Dict[str, Any]:
    """What one plate is drawn from inside its widened frame:
    ``{"reach", "ground", "story_keys"}``.

    ``ground`` digests the fields it crops, the towns, forts, roads, sea
    lanes, railways, river reaches, deltas, places of power and leylines
    that touch it (as the plate draws them, not by their numbers in the
    world's lists), the plate's own record, the render settings and the
    code; ``story_keys`` are the realms, towns, rivers, places of power and
    named sites on it, whose names :func:`plate_story_digest` reads; and
    ``reach`` is the two together, which a local rebuild compares.
    """
    reach = plate_reach(plate, grid)
    rows = np.flatnonzero(reach.any(axis=1))
    cols = np.flatnonzero(reach.any(axis=0))

    def crop(field: Any) -> Any:
        if field is None or np.shape(field) != reach.shape:
            return None
        return np.asarray(field)[rows[0]:rows[-1] + 1][:, cols]

    def at(row: Any, col: Any) -> bool:
        try:
            return bool(reach[int(np.clip(int(row), 0, grid.h - 1)), int(col) % grid.w])
        except (TypeError, ValueError):
            return False

    hyd, civ, settle, fant, tec = sim.hyd, sim.civ, sim.settle, sim.fant, sim.tec
    realm = getattr(settle, "realm", None)
    fields = [sim.elev, sim.land, sim.biome_id, sim.canopy, hyd.is_river, hyd.drainage_km2,
              hyd.lake, hyd.salt_pan, getattr(hyd, "channel_exclusion_mask", None),
              getattr(shown_lakes, "lake", None), getattr(shown_lakes, "salt_pan", None),
              getattr(fant, "id_map", None), getattr(fant, "intensity", None), realm,
              getattr(tec, "ridge_skeleton_mask", None)]
    towns = {f"{prefix}{index}": record
             for prefix, records in (("C", getattr(civ, "cradles", None)),
                                     ("s", getattr(civ, "secondary", None)),
                                     ("t", getattr(civ, "towns", None)))
             for index, record in enumerate(records or [], 1)
             if isinstance(record, Mapping) and at(record.get("row"), record.get("col"))}
    # Each line by its course and what it is, not its number or place in the
    # world's list: a local rebuild that routes one road fewer near its edit
    # moves the numbers past the end (world/local_peoples.py ``slots``), and
    # the sea lanes it keeps come back in another order.
    lines = {}
    for kind, extras in (("roads", ("road_class", "road_kind", "road_names")),
                         ("sea_lanes", ("sea_lane_names", "sea_lane_access")),
                         ("railways", ("railway_class", "railway_names"))):
        rows_of = [list(getattr(settle, extra, None) or []) for extra in extras]
        lines[kind] = sorted(
            ([cells, [row[index] if index < len(row) else None for row in rows_of]]
             for index, path in enumerate(getattr(settle, kind, None) or [])
             for cells in [_cells_in(path, reach)] if cells is not None),
            key=lambda line: (line[0].shape, line[0].tobytes(), repr(line[1])))
    if getattr(settle, "river_services", None):
        # Recorded river services, counted only when present so plates without
        # river services keep the exact digest they had.
        rs_extras = [list(getattr(settle, extra, None) or [])
                     for extra in ("river_service_class", "river_service_names",
                                   "river_service_reaches", "river_service_direction")]
        lines["river_services"] = sorted(
            ([cells, [row[index] if index < len(row) else None for row in rs_extras]]
             for index, path in enumerate(settle.river_services)
             for cells in [_cells_in(path, reach)] if cells is not None),
            key=lambda line: (line[0].shape, line[0].tobytes(), repr(line[1])))
    if getattr(settle, "walls", None):
        # The author's walls (world/walls.py), counted only by a world that
        # has one, so a plate without walls keeps the digest it had.
        kinds = list(getattr(settle, "wall_class", None) or [])
        titles = list(getattr(settle, "wall_names", None) or [])
        lines["walls"] = [[cells, kinds[index] if index < len(kinds) else None,
                           titles[index] if index < len(titles) else None]
                          for index, path in enumerate(settle.walls)
                          for cells in [_cells_in(path, reach)] if cells is not None]
    present = (sorted(int(v) for v in np.unique(crop(realm))) if crop(realm) is not None
               else [])
    names = names or {}
    sites = sorted({tuple(cell) for kind in ("lake_sites", "ocean_sites", "water_sites")
                    for site in names.get(kind) or [] if isinstance(site, Mapping)
                    for cell in [_site_cell(site)] if cell is not None and at(*cell)})
    reaches = []
    for record in getattr(hyd, "river_reaches", None) or getattr(hyd, "rivers", None) or []:
        path = np.asarray(record.get("path") if isinstance(record, Mapping) else None)
        if path.size and path.dtype.kind in "iu" and path.ndim == 1:
            if reach.ravel()[np.clip(path, 0, reach.size - 1)].any():
                reaches.append({key: record[key] for key in _REACH_DRAWN if key in record})
        else:
            reaches.append(record)
    places = [[index, region] for index, region in enumerate(getattr(fant, "regions", None) or [], 1)
              if isinstance(region, Mapping)
              and (cell := _power_cell(grid, region)) is not None and at(*cell)]
    keys = {
        "realms": present,
        "towns": sorted(towns),
        "sites": [list(cell) for cell in sites],
        "rivers": _courses_in(hyd, (names.get("feature_order") or {}).get("rivers"), reach),
        "powers": [index for index, _region in places],
    }
    digest = hashlib.sha256()
    _feed(digest, {
        "code": _grid_code_fingerprint(grid),
        # The title is a name, read with the others (plate_story_digest).
        "plate": {key: value for key, value in plate.items() if key != "title"},
        "config": {key: value for key, value in omit_unused_ring_choices(dataclasses.asdict(cfg)).items()
                   if key != "out_dir"} if dataclasses.is_dataclass(cfg) else repr(cfg),
        "fields": [crop(field) for field in fields],
        "towns": towns,
        "forts": [fort for fort in getattr(settle, "forts", None) or []
                  if isinstance(fort, Mapping) and at(fort.get("row"), fort.get("col"))],
        "lines": lines,
        "reaches": reaches,
        "deltas": [{key: delta[key] for key in _DELTA_DRAWN if key in delta}
                   for delta in getattr(hyd, "deltas", None) or []
                   if isinstance(delta, Mapping) and at(delta.get("row"), delta.get("col"))],
        "powers": sorted(({key: value for key, value in region.items() if key != "name"}
                          for _index, region in places), key=repr),
        "leylines": [[point for point in line
                      if (cell := _power_cell(grid, {"lat": point[0], "lon": point[1]}))
                      is not None and at(*cell)]
                     for line in getattr(fant, "leylines", None) or []],
    })
    ground = digest.hexdigest()
    return {"reach": _reach_of(ground, plate_story_digest(names, keys, plate.get("title"))),
            "ground": ground, "story_keys": keys}


def plate_reach_digest(plate: Mapping[str, Any], grid: Any, cfg: Any, sim: Any,
                       names: Mapping[str, Any], shown_lakes: Any) -> str:
    """What one plate is drawn from inside its widened frame, as a digest
    (:func:`plate_reach_record`)."""
    return plate_reach_record(plate, grid, cfg, sim, names, shown_lakes)["reach"]


def _file_sha256(path: str) -> Optional[str]:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def plate_record(world_dir: str) -> Dict[str, Any]:
    """What the plates on disk were drawn from, when a checkpoint stands behind them."""
    folder = cache_dir(world_dir)
    if not os.path.isfile(os.path.join(folder, DATA_NAME)):
        return {}
    try:
        with open(os.path.join(folder, PLATES_NAME), encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return {}
    plates = record.get("plates") if isinstance(record, Mapping) else None
    return dict(plates) if isinstance(plates, Mapping) else {}


def kept_plate(world_dir: str, record: Mapping[str, Any], stem: str,
               fingerprint: str, plan: List[int], files: Iterable[str], *,
               key: str = "fingerprint") -> bool:
    """Whether a plate's files on disk are the ones this story and plan would draw.

    ``key`` is the digest compared: the story's ``fingerprint`` for a rebuild
    that resumed after the simulation, the plate's ``reach``
    (:func:`plate_reach_digest`) for a local rebuild.
    """
    entry = record.get(stem)
    if (not isinstance(entry, Mapping) or not fingerprint or entry.get(key) != fingerprint
            or list(entry.get("plan") or []) != list(plan)):
        return False
    hashes = entry.get("files")
    wanted = sorted(files)
    if not isinstance(hashes, Mapping) or sorted(hashes) != wanted or not wanted:
        return False
    return all(_file_sha256(os.path.join(world_dir, name)) == hashes[name] for name in wanted)


def write_plate_record(world_dir: str,
                       drawn: Mapping[str, Tuple[str, List[int], Iterable[str], Any]]) -> None:
    """Record each plate's fingerprint, the plan it was drawn to, its files'
    hashes and its reach: :func:`plate_reach_record`, or its digest alone."""
    plates = {}
    for stem, (fingerprint, plan, files, reach) in drawn.items():
        hashes = {name: _file_sha256(os.path.join(world_dir, name)) for name in files}
        if hashes and all(hashes.values()):
            plates[stem] = {"fingerprint": fingerprint, "plan": list(plan), "files": hashes,
                            **(dict(reach) if isinstance(reach, Mapping) else {"reach": reach})}
    _write_plates(world_dir, plates)


def _write_plates(world_dir: str, plates: Mapping[str, Any]) -> None:
    folder = cache_dir(world_dir)
    os.makedirs(folder, exist_ok=True)
    with replacing(os.path.join(folder, PLATES_NAME)) as temporary:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": SCHEMA_VERSION, "plates": dict(plates)}, handle)


def restamp_plates(world_dir: str, redrawn: Mapping[str, Mapping[str, Any]],
                   names: Mapping[str, Any]) -> int:
    """Record plates drawn again from the saved world without a rebuild.

    ``redrawn`` is ``{stem: {"plan": [...], "title": ...}}`` for each plate a
    label redraw (world/deferred_atlas.py) drew from the same simulation
    with ``names``. Its files changed, so the record no longer matched them
    and the next local rebuild drew every plate again: a Refresh atlas
    labels before a small sculpt cost the whole atlas. Each plate's ground
    stands as recorded; its story is read again from the names
    (:func:`plate_story_digest`) and its files are hashed as they now are.
    A plate the record cannot follow (no story keys, no plan, a file
    missing) is dropped from it, to be drawn again; the story-only
    fingerprint is dropped as well, since it was read with the old names.
    Returns how many plates were restamped.
    """
    record = plate_record(world_dir)
    if not record:
        return 0
    restamped = 0
    for stem, drawn in redrawn.items():
        entry = record.get(stem)
        if not isinstance(entry, Mapping):
            continue
        plan = drawn.get("plan")
        hashes = {name: _file_sha256(os.path.join(world_dir, name))
                  for name in entry.get("files") or {}}
        if not entry.get("ground") or not plan or not hashes or not all(hashes.values()):
            record.pop(stem)
            continue
        story = plate_story_digest(names, entry.get("story_keys") or {}, drawn.get("title"))
        record[stem] = dict(entry, plan=list(plan), files=hashes, fingerprint=None,
                            reach=_reach_of(str(entry["ground"]), story))
        restamped += 1
    _write_plates(world_dir, record)
    return restamped
