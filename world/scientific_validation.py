"""Actionable scientific invariants for synthetic and saved CartoVox worlds."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Sequence
from zipfile import BadZipFile

import numpy as np

from .built_ground import URBAN_LOSS_FRACTION
from .field_schema import (
    ARCHIVE_SCHEMA_VERSION, DUNE_FIELDS, DUNE_SIZE_FIELDS, GEOLOGIC_FIELDS, GEOLOGIC_RECORD_FIELDS,
    REQUIRED_V1_COMPANIONS,
    REQUIRED_V1_FIELDS, REQUIRED_V2_FIELDS, REQUIRED_V2_COMPANIONS,
    category_bounds, storage_contract,
)

if TYPE_CHECKING:
    from .publication_cache import ResultMemo


VALIDATION_SCHEMA_VERSION = 2
_PUBLISHING_CHECKS = ContextVar('publishing_field_checks', default=False)
SIMULATION_STATE_FILES = (
    "world_data.npz", "world_config.json", "hydrology_graph.json",
    "tectonic_provenance.json", "orbital_provenance.json",
)
FIELD_CONTRACTS = {
    'sealed_runoff_schema': {'units': 'version', 'minimum': 1, 'maximum': 1},
    'surface_liquid_schema': {'units': 'version', 'minimum': 1, 'maximum': 1},
    **{f'surface_liquid_{season}_mm': {'units': 'mm/year' if season == 'annual' else 'mm in season', 'minimum': 0.0}
       for season in ('midwinter', 'spring', 'midsummer', 'autumn', 'annual')},
    'groundwater_flux_schema': {'units': 'version', 'minimum': 1, 'maximum': 1},
    'groundwater_recharge_mm_yr': {'units': 'mm/year', 'minimum': 0.0},
    'groundwater_baseflow_mm_yr': {'units': 'mm/year', 'minimum': 0.0},
    'erosion_flow_model_version': {'units': 'version', 'minimum': 1, 'maximum': 2},
    'terrain_slope_schema': {'units': 'version', 'minimum': 1, 'maximum': 1},
    'terrain_slope_m_m': {'units': 'm/m', 'minimum': 0.0},
    'hydrology_conditioning_schema': {'units': 'version', 'minimum': 1, 'maximum': 2},
    'snow_reflection_model_version': {'units': 'version', 'minimum': 1, 'maximum': 1},
    "boundary_intensity": {"units": "relative index", "minimum": 0.0, "maximum": 1.4},
    "snowmelt_fraction": {"units": "melt input / runoff ratio", "minimum": 0.0},
    "snowpack_mm": {"units": "mm water equivalent", "minimum": 0.0},
    "snowpack_initial_mm": {"units": "mm water equivalent", "minimum": 0.0},
    "snow_accumulation_mm_yr": {"units": "mm water equivalent/year", "minimum": 0.0},
    "snow_model_version": {"units": "version", "minimum": 1, "maximum": 2},
    "soil_water_model_version": {"units": "version", "minimum": 3, "maximum": 3},
    "soil_water_capacity_mm": {"units": "mm", "minimum": 1.0, "maximum": 2000.0},
    **{f"soil_water_{key}_mm": {"units": "mm/year", "minimum": 0.0}
       for key in ("pet", "aet", "deficit", "surplus")},
    **{f"soil_water_{season}_{quantity}": (
        {"units": "250ths of capacity", "minimum": 0, "maximum": 250} if quantity == "storage"
        else {"units": "mm in season", "minimum": 0.0})
       for season in ("midwinter", "spring", "midsummer", "autumn")
       for quantity in ("aet_mm", "deficit_mm", "surplus_mm", "storage")},
    "elevation": {"units": "m"},
    "land": {"units": "boolean"},
    "temp_annual": {"units": "degC"},
    "temp_warmest": {"units": "degC"},
    "temp_coldest": {"units": "degC"},
    "precip_annual": {"units": "mm/year", "minimum": 0.0},
    # This is precipitation / the Koppen dry-climate threshold (not PET/P).
    # A larger value is wetter. The denominator has a 60 mm/year floor.
    "aridity": {"units": "index", "minimum": 0.0},
    "runoff_annual_mm": {"units": "mm/year", "minimum": 0.0},
    "flow_angle_rad": {"units": "radian", "minimum": 0.0,
                       "maximum": float(np.float32(2.0 * np.pi))},
    "dune_drift_deg": {"units": "degree", "minimum": -1.0, "maximum": 360.0},
    "dune_sand_thickness_m": {"units": "m", "minimum": 0.0, "maximum": 100.0},
    "dune_height_m": {"units": "m", "minimum": 0.0, "maximum": 600.0},
    "soil_fertility": {"units": "fraction", "minimum": 0.0, "maximum": 1.0},
    "resource_prospectivity": {"units": "fraction", "minimum": 0.0,
                               "maximum": 1.0},
    "glacial_intensity": {"units": "fraction", "minimum": 0.0,
                          "maximum": 1.0},
}
# These historical broad review bands are not mathematical invariants. An
# unusual authored planet may exceed them without corrupting its saved data.
# Keep them visible as warnings, separate from the generation write guard.
PLAUSIBILITY_BOUNDS = {
    "elevation": {"minimum": -30000.0, "maximum": 30000.0},
    "temp_annual": {"minimum": -150.0, "maximum": 100.0},
    "temp_warmest": {"minimum": -150.0, "maximum": 110.0},
    "temp_coldest": {"minimum": -170.0, "maximum": 100.0},
    "precip_annual": {"maximum": 40000.0},
    "aridity": {"maximum": 1000.0},
    "runoff_annual_mm": {"maximum": 100000.0},
}
REQUIRED_SAVED_FIELDS = (
    "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
    "precip_annual", "biome_id",
)


@dataclass(frozen=True)
class InvariantResult:
    id: str
    status: str
    message: str
    evidence: Mapping[str, Any]
    location: Mapping[str, int] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _first_location(mask: np.ndarray) -> dict[str, int] | None:
    indices = np.argwhere(mask)
    if not len(indices):
        return None
    point = indices[0]
    if len(point) == 0:
        return {"index": 0}
    if len(point) == 1:
        return {"index": int(point[0])}
    return {"row": int(point[-2]), "column": int(point[-1])}


def array_contract(name: str, values: np.ndarray, *, shape: tuple[int, ...],
                   units: str, minimum: float | None = None,
                   maximum: float | None = None,
                   kind: str | None = None, missing: int | None = None) -> InvariantResult:
    """Check declared shape, units, finiteness, and inclusive bounds."""

    array = np.asarray(values)
    if array.shape != shape:
        return InvariantResult(
            f"array.{name}", "error",
            f"{name} has shape {array.shape}, expected {shape}",
            {"units": units, "shape": list(array.shape),
             "expected_shape": list(shape)})
    valid_type = {
        "uint64": array.dtype.kind == "u" and array.itemsize == 8,
        "boolean": np.issubdtype(array.dtype, np.bool_),
        "integer": np.issubdtype(array.dtype, np.integer),
        "real": (np.issubdtype(array.dtype, np.floating)
                 or np.issubdtype(array.dtype, np.integer)),
        None: (np.issubdtype(array.dtype, np.floating)
               or np.issubdtype(array.dtype, np.integer)
               or np.issubdtype(array.dtype, np.bool_)),
    }[kind]
    if not valid_type:
        return InvariantResult(
            f"array.{name}", "error", f"{name} has the wrong data type",
            {"units": units, "dtype": str(array.dtype), "expected_kind": kind or "real or boolean"})
    if array.size == 0:
        return InvariantResult(
            f"array.{name}", "error", f"{name} is empty",
            {"units": units, "cell_count": 0})
    finite = np.isfinite(array)
    if not finite.all():
        return InvariantResult(
            f"array.{name}", "error", f"{name} contains non-finite values",
            {"units": units, "non_finite_count": int((~finite).sum())},
            _first_location(~finite))
    out_of_range = np.zeros(shape, dtype=bool)
    if minimum is not None:
        out_of_range |= array < minimum
    if maximum is not None:
        out_of_range |= array > maximum
    if missing is not None:
        out_of_range &= array != missing
    if out_of_range.any():
        return InvariantResult(
            f"array.{name}", "error", f"{name} exceeds its declared bounds",
            {"units": units, "minimum": float(np.min(array)),
             "maximum": float(np.max(array)), "allowed_minimum": minimum,
             "allowed_maximum": maximum,
             "out_of_range_count": int(out_of_range.sum())},
            _first_location(out_of_range))
    return InvariantResult(
        f"array.{name}", "pass", f"{name} is finite and bounded",
        {"units": units, "minimum": float(np.min(array)),
         "maximum": float(np.max(array)), "cell_count": int(array.size)})


def seasonal_temperature_order(
    warmest: np.ndarray, annual: np.ndarray, coldest: np.ndarray,
    *, tolerance_c: float = 1e-5,
) -> InvariantResult:
    """Require warmest >= annual >= coldest at every comparable cell."""

    warmest = np.asarray(warmest, dtype=float)
    annual = np.asarray(annual, dtype=float)
    coldest = np.asarray(coldest, dtype=float)
    if warmest.shape != annual.shape or annual.shape != coldest.shape:
        return InvariantResult(
            "climate.seasonal_order", "error",
            "Seasonal temperature fields do not share one shape",
            {"warmest": list(warmest.shape), "annual": list(annual.shape),
             "coldest": list(coldest.shape)})
    nonfinite = ~np.isfinite(warmest) | ~np.isfinite(annual) | ~np.isfinite(coldest)
    if nonfinite.any():
        return InvariantResult(
            "climate.seasonal_order", "error",
            "Seasonal temperature ordering cannot be verified with non-finite values",
            {"non_finite_count": int(nonfinite.sum())}, _first_location(nonfinite))
    invalid = ((warmest + tolerance_c < annual)
               | (annual + tolerance_c < coldest))
    return InvariantResult(
        "climate.seasonal_order", "error" if invalid.any() else "pass",
        ("Seasonal temperature ordering is violated"
         if invalid.any() else "Warmest, annual, and coldest fields are ordered"),
        {"units": "degC", "violation_count": int(invalid.sum()),
         "tolerance_c": tolerance_c},
        _first_location(invalid))


def budget_closure(identifier: str, *, sources: Sequence[float],
                   sinks: Sequence[float], storage_change: float = 0.0,
                   relative_tolerance: float = 0.01,
                   units: str = "unknown") -> InvariantResult:
    """Check sources - sinks - storage change against a declared tolerance."""

    source_total = float(np.sum(np.asarray(sources, dtype=float)))
    sink_total = float(np.sum(np.asarray(sinks, dtype=float)))
    residual = source_total - sink_total - float(storage_change)
    scale = max(abs(source_total), abs(sink_total), abs(float(storage_change)), 1e-12)
    relative = abs(residual) / scale
    passed = np.isfinite(relative) and relative <= relative_tolerance
    return InvariantResult(
        f"budget.{identifier}", "pass" if passed else "error",
        (f"{identifier} budget closes within tolerance" if passed else
         f"{identifier} budget leaves an unresolved residual"),
        {"units": units, "sources": source_total, "sinks": sink_total,
         "storage_change": float(storage_change), "residual": residual,
         "relative_error": relative,
         "relative_tolerance": relative_tolerance})


def downstream_graph(receivers: np.ndarray, *,
                     active: np.ndarray | None = None,
                     sink: int = -1) -> InvariantResult:
    """Require in-range receiver indices and an acyclic active graph."""

    receiver = np.asarray(receivers, dtype=np.int64).reshape(-1)
    enabled = (np.ones(receiver.size, dtype=bool) if active is None
               else np.asarray(active, dtype=bool).reshape(-1))
    invalid = enabled & (receiver != sink) & (
        (receiver < 0) | (receiver >= receiver.size))
    if invalid.any():
        return InvariantResult(
            "hydrology.downstream_graph", "error",
            "A downstream receiver points outside the grid",
            {"invalid_receiver_count": int(invalid.sum()),
             "node_count": int(receiver.size)}, _first_location(invalid))
    state = np.zeros(receiver.size, dtype=np.int8)
    cycle_node = None
    for origin in np.flatnonzero(enabled):
        if state[origin] == 2:
            continue
        chain = []
        positions = {}
        node = int(origin)
        while (node != sink and enabled[node] and state[node] != 2):
            if node in positions:
                cycle_node = node
                break
            positions[node] = len(chain)
            chain.append(node)
            target = int(receiver[node])
            node = target
        for visited in chain:
            state[visited] = 2
        if cycle_node is not None:
            break
    return InvariantResult(
        "hydrology.downstream_graph", "error" if cycle_node is not None else "pass",
        ("The downstream graph contains a cycle" if cycle_node is not None else
         "The downstream graph is in-range and acyclic"),
        {"node_count": int(receiver.size), "cycle_node": cycle_node},
        None if cycle_node is None else {"index": int(cycle_node)})


def downhill_flow(elevation: np.ndarray, receivers: np.ndarray, *,
                  exception_mask: np.ndarray | None = None,
                  tolerance_m: float = 1e-5, sink: int = -1) -> InvariantResult:
    """Require receiver elevation not to rise outside documented exceptions."""

    elevation = np.asarray(elevation, dtype=float).reshape(-1)
    receiver = np.asarray(receivers, dtype=np.int64).reshape(-1)
    exceptions = (np.zeros(elevation.size, dtype=bool) if exception_mask is None
                  else np.asarray(exception_mask, dtype=bool).reshape(-1))
    active = (receiver != sink) & (receiver >= 0) & (receiver < receiver.size)
    rise = np.zeros(elevation.size, dtype=float)
    rise[active] = elevation[receiver[active]] - elevation[active]
    invalid = active & ~exceptions & (rise > tolerance_m)
    return InvariantResult(
        "hydrology.downhill_flow", "error" if invalid.any() else "pass",
        ("Flow rises outside a documented lake/flat exception"
         if invalid.any() else "Flow is downhill outside documented exceptions"),
        {"units": "m", "violation_count": int(invalid.sum()),
         "maximum_rise_m": float(np.max(rise[invalid])) if invalid.any() else 0.0,
         "exception_count": int(exceptions.sum()), "tolerance_m": tolerance_m},
        _first_location(invalid))


def route_connectivity(nodes: Sequence[str],
                       edges: Sequence[tuple[str, str]]) -> InvariantResult:
    """Require every declared place to be reachable in the route graph."""

    names = list(dict.fromkeys(str(node) for node in nodes))
    adjacency = {node: set() for node in names}
    invalid_edges = []
    for left, right in edges:
        if left not in adjacency or right not in adjacency:
            invalid_edges.append((left, right))
            continue
        adjacency[left].add(right)
        adjacency[right].add(left)
    visited = set()
    if names:
        stack = [names[0]]
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            stack.extend(adjacency[node] - visited)
    missing = [node for node in names if node not in visited]
    passed = not invalid_edges and not missing
    return InvariantResult(
        "routes.connectivity", "pass" if passed else "error",
        ("Every declared place is route-reachable" if passed else
         "The route graph has missing or unreachable places"),
        {"node_count": len(names), "edge_count": len(edges),
         "unreachable": missing, "invalid_edges": invalid_edges})


def simulation_state_digest(world_dir: Path | str) -> str:
    """Hash canonical simulation inputs/fields while excluding render outputs."""

    root = Path(world_dir)
    digest = hashlib.sha256()
    found = 0
    for filename in SIMULATION_STATE_FILES:
        path = root / filename
        if not path.is_file():
            continue
        found += 1
        digest.update(filename.encode("utf-8"))
        digest.update(b"\0")
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
    if not found:
        raise FileNotFoundError("No canonical simulation state files were found")
    return digest.hexdigest()


def _archive_report(results: Sequence[InvariantResult], version: int | None = None) -> dict[str, Any]:
    payload = [result.to_dict() for result in results]
    return {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "archive_schema_version": version,
        "kind": "atlas-saved-scientific-invariants",
        "checks": payload,
        "counts": {status: sum(row["status"] == status for row in payload)
                   for status in ("pass", "warning", "error")},
        "passed": all(row["status"] != "error" for row in payload),
    }


def validate_archive_fields(archive: Mapping[str, Any], *, _memo: ResultMemo | None = None) -> dict[str, Any]:
    """Validate one mapping/NPZ without coercing invalid values into valid data.

    Dependent checks only run after their arrays pass. Complete generated saves
    declare v2; v1 retains its original requirements. Unversioned saves get the historical contract and
    all known fields present are still checked. Unknown extension fields are
    checked for real/boolean finite data, with their semantics explicitly unknown.
    """
    results: list[InvariantResult] = []
    names = set(archive)
    version = None
    if "archive_schema_version" in names:
        raw = np.asarray(archive["archive_schema_version"])
        result = array_contract("archive_schema_version", raw, shape=(),
                                units="version", kind="integer")
        if result.status == "error":
            return _archive_report([result])
        version = int(raw)
        if version not in (1, ARCHIVE_SCHEMA_VERSION):
            return _archive_report([InvariantResult(
                "archive.schema", "error", "The archive schema is not supported",
                {"version": version, "supported": [1, ARCHIVE_SCHEMA_VERSION]})], version)
    required = set(REQUIRED_SAVED_FIELDS if version is None else
                   REQUIRED_V1_FIELDS if version == 1 else REQUIRED_V2_FIELDS)
    # A marker is evidence that a group was saved, even in an otherwise legacy
    # world. Missing part of that group is corruption, not an older format.
    if "moisture_provenance_schema" in names:
        from .moisture import SOURCE_FIELD_NAMES
        required.update(SOURCE_FIELD_NAMES)
    if "ridge_skeleton_schema" in names:
        required.update(("ridge_evidence", "ridge_skeleton_id"))
    if {'terrain_slope_schema','terrain_slope_m_m'} & names:
        required.update(('terrain_slope_schema','terrain_slope_m_m','elevation'))
    if 'hydrology_conditioning_schema' in names:
        from .conditioning_validation import EVIDENCE_FIELDS
        required.update(EVIDENCE_FIELDS)
    if "seasonal_frame_version" in names:
        from .field_schema import SEASONAL_FIELDS
        required.update(SEASONAL_FIELDS)
    if names & GEOLOGIC_FIELDS:
        required.update(GEOLOGIC_FIELDS)
    if names & GEOLOGIC_RECORD_FIELDS:
        required.update(GEOLOGIC_FIELDS | GEOLOGIC_RECORD_FIELDS)
    if names & DUNE_FIELDS:
        required.update(DUNE_FIELDS | {"land"})
    if names & DUNE_SIZE_FIELDS:
        required.update(DUNE_SIZE_FIELDS | DUNE_FIELDS | {"land"})
    if "channel_receiver" in names:
        required.update(("drainage_km2", "lake_id", "land"))
    from .drainage_validation import FIELDS as drainage_fields
    if names & drainage_fields:
        required.update(drainage_fields)
    missing = sorted(required - names)
    results.append(InvariantResult(
        "archive.required_fields", "error" if missing else "pass",
        "The saved field archive is incomplete" if missing else "All required saved fields are present",
        {"missing": missing, "archive_schema_version": version}))
    if "elevation" not in names:
        return _archive_report(results, version)
    elevation = np.asarray(archive["elevation"])
    shape = elevation.shape
    if len(shape) != 2 or any(size == 0 for size in shape):
        results.append(InvariantResult(
            "archive.grid_shape", "error", "Elevation must be a nonempty two-dimensional grid",
            {"shape": list(shape)}))
        return _archive_report(results, version)
    bounds = category_bounds()
    valid = set()
    unknown = []
    for name in sorted(names):
        contract = storage_contract(name, shape)
        member_key = None
        if _memo is not None and isinstance(archive, _ArchiveReads):
            from .publication_cache import archive_member_key, input_digest
            raw_key = archive_member_key(archive.archive, name)
            if raw_key is not None:
                member_key = input_digest((name, raw_key, shape, contract, bounds.get(name),
                    FIELD_CONTRACTS.get(name), PLAUSIBILITY_BOUNDS.get(name)))
        held = _memo.get(member_key) if member_key is not None else None
        if held is not None:
            results.extend(InvariantResult(**row) for row in held['results'])
            if held['valid']:
                valid.add(name)
            if held['unknown']:
                unknown.append(name)
            continue
        first_result = len(results)
        values = np.asarray(archive[name])
        unclassified = contract is None
        if contract is None:
            unknown.append(name)
            contract = {"shape": values.shape, "units": "unknown"}
        if name in FIELD_CONTRACTS:
            contract.update(FIELD_CONTRACTS[name])
        elif name in ("moisture_provenance_schema", "ridge_skeleton_schema", "lithology_model_version", "climate_coupling_schema", "drainage_terrain_schema"):
            contract.update(minimum=1, maximum=3 if name == "drainage_terrain_schema" else
                            2 if name == "moisture_provenance_schema" else 1)
        elif name == "seasonal_frame_version":
            contract.update(minimum=1, maximum=2)
        elif name in ("illumination_model_version", "illumination_fixed"):
            contract.update(minimum=1, maximum=1)
        elif name == "substellar_lat_deg":
            contract.update(minimum=-90.0, maximum=90.0)
        elif name == "substellar_lon_deg":
            contract.update(minimum=-180.0, maximum=180.0)
        elif name in bounds:
            contract["minimum"], contract["maximum"] = bounds[name]
        elif contract["units"] in ("fraction", "0 to 1"):
            contract.update(minimum=0.0, maximum=1.0)
        elif contract["units"] in ("mm/year", "millimetres per year", "count"):
            contract.update(minimum=0.0)
        result = array_contract(name, values, **contract)
        results.append(result)
        if result.status == "pass":
            valid.add(name)
            if name in PLAUSIBILITY_BOUNDS:
                review = array_contract(name, values, shape=values.shape,
                                        units=contract["units"], **PLAUSIBILITY_BOUNDS[name])
                if review.status == "error":
                    results.append(InvariantResult(
                        f"plausibility.{name}", "warning",
                        f"{name} lies outside the broad model review band; inspect the world's settings",
                        {**review.evidence, "scope": "plausibility, not archive integrity"},
                        review.location))
        if member_key is not None and raw_key == archive_member_key(archive.archive, name):
            _memo.put(member_key, {'results': [row.to_dict() for row in results[first_result:]],
                                   'valid': name in valid, 'unknown': unclassified})
    if unknown:
        results.append(InvariantResult(
            "archive.unknown_fields", "warning",
            "Extension fields are finite but have no known semantic contract",
            {"fields": unknown}))
    seasonal = ("temp_warmest", "temp_annual", "temp_coldest")
    if set(seasonal) <= valid:
        results.append(seasonal_temperature_order(*(archive[name] for name in seasonal)))
    if "snow_model_version" in valid and int(archive["snow_model_version"]) == 2:
        snow_fields = {"snowpack_mm", "snowpack_initial_mm", "snow_accumulation_mm_yr"}
        missing_snow = sorted(snow_fields - names)
        results.append(InvariantResult(
            "snow.required_fields", "error" if missing_snow else "pass",
            "Snow model 2 requires end storage, initial storage and annual accumulation",
            {"missing": missing_snow, "model_version": 2}))
        if snow_fields <= valid:
            initial = np.asarray(archive["snowpack_initial_mm"], dtype=float)
            accumulation = np.asarray(archive["snow_accumulation_mm_yr"], dtype=float)
            final = np.asarray(archive["snowpack_mm"], dtype=float)
            gap = np.abs(final - initial - accumulation)
            tolerance = np.maximum(.05, 2e-6 * np.maximum(initial + accumulation, final))
            violation = gap > tolerance
            results.append(InvariantResult(
                "snow.storage_change", "error" if violation.any() else "pass",
                "End snow storage must equal initial storage plus retained annual surplus",
                {"units": "mm water equivalent", "violation_count": int(violation.sum()),
                 "maximum_gap_mm": float(gap.max()), "absolute_tolerance_mm": .05,
                 "relative_tolerance": 2e-6}, _first_location(violation)))
    soil_group = {"soil_water_model_version", "soil_water_capacity_mm",
                  *(f"soil_water_{key}_mm" for key in ("pet", "aet", "deficit", "surplus"))}
    from .field_schema import SOIL_WATER_SEASONAL_FIELDS
    soil_group |= set(SOIL_WATER_SEASONAL_FIELDS)
    if names & soil_group:
        missing_soil = sorted(soil_group - valid)
        violation = np.zeros(shape, dtype=bool)
        if not missing_soil:
            pet, aet, deficit = (np.asarray(archive[f"soil_water_{key}_mm"], dtype=float)
                                 for key in ("pet", "aet", "deficit"))
            # Three whole-millimetre roundings of one balance.
            violation = (aet > pet + 1.0) | (np.abs(pet - aet - deficit) > 1.5)
        results.append(InvariantResult(
            "soil_water.balance", "error" if missing_soil or violation.any() else "pass",
            "The soil-water group must be complete, with actual evapotranspiration "
            "within demand and the deficit what demand left unmet",
            {"missing_or_invalid": missing_soil, "violation_count": int(violation.sum()),
             "model_version": 1}, _first_location(violation)))
        if not missing_soil and {"runoff_annual_mm", "land"} <= valid:
            # The rivers run on the soil's surplus: the year's runoff is what
            # the soil passed on (the groundwater returns all it takes within
            # the year), except on built ground, whose drains keep their own
            # urban loss.
            runoff = np.asarray(archive["runoff_annual_mm"], dtype=float)
            surplus = np.asarray(archive["soil_water_surplus_mm"], dtype=float)
            soil = np.asarray(archive["land"], dtype=bool)
            if "sealed_runoff_mask" in valid:
                # A new array: the archive's own land must not change.
                soil = soil & ~np.asarray(archive["sealed_runoff_mask"], dtype=bool)
            # Whole millimetres against float32 seasonal sums.
            gap = np.where(soil, np.abs(runoff - surplus), 0.0)
            unfed = gap > 1.0 + 1e-5 * runoff
            results.append(InvariantResult(
                "soil_water.feeds_rivers", "error" if unfed.any() else "pass",
                "The year's runoff must be the soil-water balance's surplus",
                {"units": "mm/year", "violation_count": int(unfed.sum()),
                 "maximum_gap_mm": float(gap.max(initial=0.0))}, _first_location(unfed)))
    from .snow_reflection import saved_reflection, VERSION_FIELD, FIELDS, ANNUAL_FIELD
    if names & {*FIELDS, ANNUAL_FIELD, VERSION_FIELD}:
        try:
            saved_reflection(archive, shape, validate_only=True)
        except ValueError as error:
            results.append(InvariantResult('snow.reflection_group', 'error', str(error), {}))
        else:
            results.append(InvariantResult('snow.reflection_group', 'pass',
                'Saved snow reflection group is complete, versioned and bounded', {'model_version': 1}))
    sealed_group = {'sealed_runoff_schema', 'sealed_runoff_mask', 'sealed_glacier_melt_mm_yr',
                    'sealed_urban_loss_mm_yr'}
    if names & sealed_group:
        required_sealed = sealed_group | {'land', 'hydrology_runoff_source', 'runoff_annual_mm',
            'surface_liquid_schema', 'surface_liquid_annual_mm', 'groundwater_flux_schema',
            'groundwater_model_version', 'snow_model_version',
            'groundwater_recharge_mm_yr', 'groundwater_baseflow_mm_yr',
            'substrate_permeability', 'is_river', 'lake'}
        missing_sealed = sorted(required_sealed - valid)
        violations = np.zeros(shape, dtype=bool)
        if not missing_sealed:
            mask = np.asarray(archive['sealed_runoff_mask'], dtype=bool)
            land = np.asarray(archive['land'], dtype=bool)
            violations |= mask & (~land | ~np.asarray(archive['hydrology_runoff_source'], dtype=bool)
                                 | np.asarray(archive['is_river'], dtype=bool) | np.asarray(archive['lake'], dtype=bool))
            for key in ('groundwater_recharge_mm_yr', 'groundwater_baseflow_mm_yr', 'substrate_permeability'):
                violations |= mask & (np.asarray(archive[key]) != 0.)
            liquid = np.asarray(archive['surface_liquid_annual_mm'], dtype=float)
            glacier = np.asarray(archive['sealed_glacier_melt_mm_yr'], dtype=float)
            loss = np.asarray(archive['sealed_urban_loss_mm_yr'], dtype=float)
            runoff = np.asarray(archive['runoff_annual_mm'], dtype=float)
            # These four persisted depths are independently float32-rounded.
            tolerance = 4 * np.finfo(np.float32).eps * np.maximum(1., liquid + glacier)
            # Drains carry the liquid less the fixed urban loss, which leaves.
            violations |= mask & (np.abs(runoff + loss - liquid - glacier) > tolerance)
            violations |= mask & (np.abs(loss - URBAN_LOSS_FRACTION * (liquid + glacier)) > tolerance)
            violations |= (~mask & ((glacier != 0.) | (loss != 0.))) | (glacier < 0.) | (loss < 0.)
            active = bool(mask.any())
        else:
            active = False
        wrong_companions = sorted(key for key, expected in
            (('surface_liquid_schema', 1), ('groundwater_flux_schema', 1),
             ('groundwater_model_version', 2), ('snow_model_version', 2))
            if key in valid and int(archive[key]) != expected)
        results.append(InvariantResult('sealed.runoff_group',
            'error' if missing_sealed or wrong_companions or violations.any() or not active else 'pass',
            'Sealed drain group must be complete, active on land, dry, non-infiltrating and source-balanced',
            {'missing_or_invalid': missing_sealed, 'wrong_companion_models': wrong_companions, 'active_land': active,
             'violation_count': int(violations.sum()), 'model_version': 1}, _first_location(violations)))
    if DUNE_FIELDS | {"land"} <= valid:
        results.append(dune_field_consistency(
            archive["dune_type_id"], archive["dune_drift_deg"], archive["land"]))
    if DUNE_SIZE_FIELDS | {"dune_type_id"} <= valid:
        results.append(dune_size_consistency(
            archive["dune_type_id"], archive["dune_sand_thickness_m"], archive["dune_height_m"]))
    return _archive_report(results, version)


def dune_field_consistency(types: np.ndarray, drift: np.ndarray,
                           land: np.ndarray) -> InvariantResult:
    """Dune fields lie on land, and carry a drift exactly where they exist;
    a coastal dune belt lies on a shore."""
    from .dune_fields import COASTAL, _neighbour_any
    types = np.asarray(types)
    drift = np.asarray(drift, dtype=float)
    land = np.asarray(land, dtype=bool)
    field = types > 0
    inland = (types == COASTAL) & ~_neighbour_any(~land)
    violation = ((field & ~land)
                 | (field & ((drift < 0.0) | (drift >= 360.0)))
                 | (~field & (drift != -1.0))
                 | inland)
    return InvariantResult(
        "dunes.field_drift", "error" if violation.any() else "pass",
        "Dune fields must lie on land with a drift bearing in [0, 360), and -1 elsewhere; "
        "coastal dune belts on a shore",
        {"violation_count": int(violation.sum()), "dune_cells": int(field.sum()),
         "inland_coastal_belts": int(inland.sum())},
        _first_location(violation))


def dune_size_consistency(types: np.ndarray, thickness: np.ndarray,
                          height: np.ndarray) -> InvariantResult:
    """Sand thickness and dune height are positive on dune cells and zero elsewhere."""
    field = np.asarray(types) > 0
    thickness = np.asarray(thickness, dtype=float)
    height = np.asarray(height, dtype=float)
    violation = ((field & ~((thickness > 0.0) & (height > 0.0)))
                 | (~field & ((thickness != 0.0) | (height != 0.0))))
    return InvariantResult(
        "dunes.sand_height", "error" if violation.any() else "pass",
        "Sand thickness and dune height must be positive on dune cells and 0 elsewhere",
        {"violation_count": int(violation.sum()), "dune_cells": int(field.sum())},
        _first_location(violation))


def require_valid_generated_archive(archive: Mapping[str, Any]) -> None:
    """Publication guard: never replace an existing archive with invalid data."""
    report = validate_archive_fields(archive)
    if not report["passed"]:
        failures = "; ".join(f"{row['id']}: {row['message']}"
                             for row in report["checks"] if row["status"] == "error")
        raise ValueError(f"World archive validation failed: {failures}")


class _ArchiveReads(Mapping):
    """A bounded read-only window of decoded members for one validation pass.

    NpzFile inflates a member on every access. Dependent checks repeatedly
    read the same elevation, water and flow fields. Keep at most 32 MiB,
    and discard everything when this archive's validation ends. This never
    skips reading a new save or reuses an earlier check's verdict.
    """

    def __init__(self, archive, max_bytes=32 * 1024 ** 2):
        from collections import OrderedDict
        self.archive = archive
        self.files = archive.files
        self.max_bytes = max_bytes
        self.bytes = 0
        self.held = OrderedDict()

    def __iter__(self):
        return iter(self.files)

    def __len__(self):
        return len(self.files)

    def __contains__(self, key):
        return key in self.archive

    def __getitem__(self, key):
        if key in self.held:
            self.held.move_to_end(key)
            return self.held[key]
        value = self.archive[key]
        if isinstance(value, np.ndarray):
            value.setflags(write=False)
            if value.nbytes <= self.max_bytes:
                while self.held and self.bytes + value.nbytes > self.max_bytes:
                    self.bytes -= self.held.popitem(last=False)[1].nbytes
                self.held[key] = value
                self.bytes += value.nbytes
        return value


def validate_saved_archive(path: Path | str, *, cache_results: bool = False) -> dict[str, Any]:
    """Report corrupt/unreadable archives as failures, without loading pickle."""
    try:
        archive = np.load(path, allow_pickle=False)
        if not isinstance(archive, np.lib.npyio.NpzFile):
            raise ValueError("expected an NPZ field archive")
        from .publication_cache import ResultMemo
        memo = ResultMemo(Path(path).parent, 'archive-field-checks')
        with archive:
            result = validate_archive_fields(_ArchiveReads(archive), _memo=memo)
        if cache_results:
            memo.save()
        return result
    except (OSError, ValueError, EOFError, BadZipFile) as error:
        return _archive_report([InvariantResult(
            "archive.readable", "error", "The saved field archive cannot be read safely",
            {"reason": str(error)})])


# ---------------------------------------------------------------------------
# Saved-world validation beyond the numerical archive
# ---------------------------------------------------------------------------

MOISTURE_SOURCE_FIELDS = (
    "precip_ocean_source_mm", "precip_recycled_source_mm",
    "precip_unresolved_source_mm",
)
MOISTURE_BUDGET_SOURCES = (
    "initial_storage", "ocean_evaporation", "recycled_evapotranspiration",
    "numerical_transport_adjustment",
)
MOISTURE_BUDGET_SINKS = ("precipitation", "final_storage")
KNOWN_BASIN_TERMINALS = frozenset({
    "ocean", "closed_lake", "closed_sink", "sink", "lake", "loop"})
RIVER_RISE_WARNING_SHARE = 0.05


def moisture_source_closure(precip: np.ndarray, sources: Mapping[str, np.ndarray],
                            *, absolute_mm: float = 0.5,
                            relative: float = 0.001) -> InvariantResult:
    """Require the three source rasters to reproduce annual precipitation."""

    total = np.zeros(np.asarray(precip).shape, dtype=float)
    for name in MOISTURE_SOURCE_FIELDS:
        total += np.asarray(sources[name], dtype=float)
    reference = np.asarray(precip, dtype=float)
    tolerance = np.maximum(absolute_mm, relative * np.abs(reference))
    gap = np.abs(total - reference)
    violation = gap > tolerance
    return InvariantResult(
        "budget.moisture_sources", "error" if violation.any() else "pass",
        ("Moisture source rasters do not reproduce annual precipitation"
         if violation.any() else
         "Ocean, recycled, and unresolved sources reproduce precipitation"),
        {"units": "mm/year", "violation_count": int(violation.sum()),
         "maximum_gap_mm": float(gap.max()) if gap.size else 0.0,
         "absolute_tolerance_mm": absolute_mm, "relative_tolerance": relative},
        _first_location(violation))


def moisture_budget_from_provenance(provenance: Mapping[str, Any]) -> InvariantResult:
    """Check the saved global moisture budget with its declared tolerance."""

    budget = provenance.get("budget") or {}
    missing = [key for key in (*MOISTURE_BUDGET_SOURCES, *MOISTURE_BUDGET_SINKS)
               if key not in budget]
    if missing:
        return InvariantResult(
            "budget.moisture_global", "warning",
            "The saved moisture budget lacks explicit source/sink terms",
            {"missing": missing})
    tolerance = float(provenance.get("closure_tolerance_relative") or 1e-8)
    return budget_closure(
        "moisture_global",
        sources=[float(budget[key]) for key in MOISTURE_BUDGET_SOURCES],
        sinks=[float(budget[key]) for key in MOISTURE_BUDGET_SINKS],
        relative_tolerance=tolerance,
        units=str((provenance.get("units") or {}).get("budget") or "mm/year"))


def _flow_rises(elevation, receivers, land, exceptions, tolerance_m):
    """Assess every active branch, but count each source cell only once."""
    shape = np.asarray(land).shape
    elevation = np.asarray(elevation, dtype=float).reshape(-1)
    receiver = np.asarray(receivers, dtype=np.int64).reshape(-1, elevation.size)
    active = (np.asarray(land, dtype=bool).reshape(1, -1) & (receiver >= 0)
              & (receiver < elevation.size))
    rise = np.zeros(receiver.shape, dtype=float)
    for branch in range(len(receiver)):
        cells = active[branch]
        rise[branch, cells] = elevation[receiver[branch, cells]] - elevation[cells]
    exceptions = np.asarray(exceptions, dtype=bool).reshape(-1)
    climbs = (active & (rise > tolerance_m)).any(axis=0)
    violation = climbs & ~exceptions
    evidence = {
        "units": "m", "active_count": int(active.any(axis=0).sum()),
        "active_edge_count": int(active.sum()),
        "violation_count": int(violation.sum()),
        "maximum_rise_m": float(rise[:, violation].max()) if violation.any() else 0.0,
        "exception_count": int(exceptions.sum()),
        "exception_rise_count": int((climbs & exceptions).sum()),
        "maximum_exception_rise_m": (float(rise[:, climbs & exceptions].max())
                                     if (climbs & exceptions).any() else 0.0),
        "tolerance_m": tolerance_m,
    }
    return evidence, violation.reshape(shape), active.any(axis=0).reshape(shape)


def river_flow_against_saved_elevation(
        elevation: np.ndarray, receivers: np.ndarray, *, land: np.ndarray,
        is_river: np.ndarray | None, exception_mask: np.ndarray,
        tolerance_m: float = 1e-5, conditioned_surfaces_saved: bool = False,
        ) -> InvariantResult:
    """Describe routed edges against delivered terrain, not hydraulic potential.

    Receivers may contain one or both branches; inactive slots must be -1.
    Lake/depression handling is counted separately. Remaining river-cell rises
    above the warning share require inspecting the terrain/routing difference.
    """
    evidence, violation, active = _flow_rises(
        elevation, receivers, land, exception_mask, tolerance_m)
    river = (np.asarray(is_river, dtype=bool).reshape(-1)
             if is_river is not None else active.reshape(-1))
    river_active = (river & active.reshape(-1)
                    & ~np.asarray(exception_mask, dtype=bool).reshape(-1))
    river_share = (float((violation.reshape(-1) & river).sum()) / float(river_active.sum())
                   if river_active.any() else 0.0)
    status = "warning" if river_share > RIVER_RISE_WARNING_SHARE else "pass"
    return InvariantResult(
        "hydrology.downhill_flow_saved_elevation", status,
        ("Many routed river cells rise on the displayed terrain; compare "
         "the conditioned surfaces" if status == "warning" else
         "Displayed-terrain river rises stay within the warning band "
         "outside lake and depression handling"),
        {**evidence, "surface": "elevation", "river_violation_share": river_share,
         "assessed_river_count": int(river_active.sum()),
         "warning_share": RIVER_RISE_WARNING_SHARE,
         "conditioned_surfaces_saved": conditioned_surfaces_saved,
         "note": ("This compares active distributed-flow edges with delivered "
                  "terrain, which can differ after conditioning and erosion. "
                  + ("Filled and routing surfaces are assessed separately."
                     if conditioned_surfaces_saved else
                     "Conditioned surfaces are unavailable; this does not "
                     "establish a routing failure."))},
        _first_location(violation))


def saved_hydrology_checks(archive: Mapping[str, Any]) -> list[InvariantResult]:
    """Validate positive-fraction flow and its saved hydraulic evidence."""
    required = ("land", "elevation", "flow_receiver_a", "flow_receiver_b",
                "flow_fraction_a", "flow_fraction_b")
    missing = [name for name in required if name not in archive]
    if missing:
        return [InvariantResult(
            "hydrology.flow_evidence", "warning",
            "Distributed-flow validation is unavailable: required fields were not saved",
            {"missing": missing})]
    fields = {name: np.asarray(archive[name]) for name in required}
    shape = fields["elevation"].shape
    errors = []
    for name, values in fields.items():
        result = array_contract(name, values, shape=shape,
                                units="fraction" if "fraction" in name else "grid field",
                                minimum=0.0 if "fraction" in name else None,
                                maximum=1.0 if "fraction" in name else None)
        if result.status == "error":
            errors.append(result)
        elif "receiver" in name and not np.issubdtype(values.dtype, np.integer):
            errors.append(InvariantResult(
                f"array.{name}", "error", f"{name} must contain integer cell indices",
                {"dtype": str(values.dtype)}))
    for name in ("lake", "depression_id", "is_river",
                 "hydrology_filled_elevation_m", "hydrology_routing_elevation_m"):
        if name in archive:
            fields[name] = np.asarray(archive[name])
            result = array_contract(name, fields[name], shape=shape, units=(
                "m" if name.endswith("_m") else "grid field"))
            if result.status == "error":
                errors.append(result)
    if errors:
        return errors
    land = fields["land"].astype(bool)
    receiver = np.stack([fields[f"flow_receiver_{key}"] for key in ("a", "b")])
    fraction = np.stack([fields[f"flow_fraction_{key}"] for key in ("a", "b")])
    # Accumulation uses every strictly positive fraction, including tiny
    # secondary branches. The channel-selection threshold is a different rule.
    active = land[None, ...] & (fraction > 0.0)
    invalid = active & ((receiver < 0) | (receiver >= land.size))
    total = fraction.sum(axis=0)
    unclosed = land & active.any(axis=0) & (np.abs(total - 1.0) > 1e-6)
    if invalid.any() or unclosed.any():
        return [InvariantResult(
            "hydrology.flow_evidence", "error",
            "Active flow has an invalid receiver or fractions that do not sum to one",
            {"invalid_receiver_count": int(invalid.sum()),
             "fraction_sum_violation_count": int(unclosed.sum()),
             "fraction_sum_tolerance": 1e-6},
            _first_location(invalid.any(axis=0) | unclosed))]
    # Zero-fraction slots can contain uphill neighbours or apparent loops.
    # They carry no water and must not participate in either check.
    receiver = np.where(active, receiver, -1).astype(np.int64).reshape(2, -1)
    active = active.reshape(2, -1)
    indegree = np.bincount(receiver[active], minlength=land.size)
    nodes = active.any(axis=0)
    nodes[receiver[active]] = True
    ready = np.flatnonzero(nodes & (indegree == 0)).tolist()
    while ready:
        cell = ready.pop()
        for target in receiver[:, cell]:
            if target >= 0:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(int(target))
    blocked = nodes & (indegree > 0)
    results = [InvariantResult(
        "hydrology.downstream_graph", "error" if blocked.any() else "pass",
        ("Active distributed flow contains a cycle" if blocked.any() else
         "Both active distributed-flow branches form an acyclic graph"),
        {"node_count": int(nodes.sum()), "active_edge_count": int(active.sum()),
         "ignored_zero_fraction_slots": int((land[None, ...] & (fraction == 0.0)).sum()),
         "blocked_node_count": int(blocked.sum()), "fraction_threshold": 0.0},
        _first_location(blocked.reshape(shape)))]
    exceptions = np.zeros(shape, dtype=bool)
    if "lake" in fields:
        exceptions |= fields["lake"].astype(bool)
    if "depression_id" in fields:
        exceptions |= fields["depression_id"] >= 0
    surfaces = ("hydrology_filled_elevation_m", "hydrology_routing_elevation_m")
    missing_surfaces = [name for name in surfaces if name not in fields]
    if missing_surfaces:
        results.append(InvariantResult(
            "hydrology.conditioned_surfaces", "warning",
            "Conditioned-surface validation is incomplete: surface fields were not saved",
            {"missing": missing_surfaces}))
    for surface, label, identifier in (
            (surfaces[0], "Filled hydraulic potential", "filled_elevation"),
            (surfaces[1], "Routing surface", "routing_elevation")):
        if surface not in fields:
            continue
        mask = np.zeros(shape, bool) if surface == surfaces[0] else exceptions
        evidence, violation, _active = _flow_rises(
            fields[surface], receiver, land, mask, 1e-5)
        results.append(InvariantResult(
            f"hydrology.downhill_flow_{identifier}",
            "error" if violation.any() else "pass",
            f"{label} " + ("has unexplained uphill flow" if violation.any() else
                            "supports active flow outside the stated exceptions"),
            {**evidence, "surface": surface,
             "exception_scope": ("none" if surface == surfaces[0] else
                                 "saved lake and depression source cells; includes hydraulic breaches")},
            _first_location(violation)))
    results.append(river_flow_against_saved_elevation(
        fields["elevation"], receiver, land=land, is_river=fields.get("is_river"),
        exception_mask=exceptions, conditioned_surfaces_saved=not missing_surfaces))
    return results


def drainage_accumulation(archive: Mapping[str, Any], *, radius_km: float) -> InvariantResult:
    """Saved drainage area is area accumulated along the saved channel receivers.

    An independent replay: a fresh Kahn traversal of ``channel_receiver``
    hands each land cell's area and everything it gathered to its one
    receiver; a sea cell keeps what arrives. A lake is one node: every cell
    of an open lake (one whose surface runs on to an outlet) carries the most
    any of its cells gathers, every cell of a closed lake the sum of all it
    gathers. Any other drainage would not add up along the rivers.
    """
    identifier = "hydrology.drainage_accumulation"
    if "channel_receiver" not in archive:
        return InvariantResult(
            identifier, "warning",
            "This older world saved no channel receivers; its drainage area cannot be replayed",
            {"missing": ["channel_receiver"]})
    land_name = "hydrology_runoff_source" if "hydrology_runoff_source" in archive else "land"
    required = ("drainage_km2", "lake_id", land_name)
    missing = [name for name in required if name not in archive]
    if missing:
        return InvariantResult(
            identifier, "error", "Drainage replay evidence is missing", {"missing": missing})
    receiver = np.asarray(archive["channel_receiver"])
    shape = receiver.shape
    saved = np.asarray(archive["drainage_km2"], dtype=float).reshape(-1)
    lake = np.asarray(archive["lake_id"]).reshape(-1)
    land = np.asarray(archive[land_name], dtype=bool).reshape(-1)
    n = receiver.size
    if (len(shape) != 2 or not np.issubdtype(receiver.dtype, np.integer)
            or saved.size != n or lake.size != n or land.size != n):
        return InvariantResult(
            identifier, "error", "Channel receivers must be integer cells on the saved grid",
            {"shape": list(shape), "dtype": str(receiver.dtype)})
    receiver = receiver.astype(np.int64).reshape(-1)
    invalid = (receiver < -1) | (receiver >= n) | (~land & (receiver >= 0))
    if invalid.any():
        return InvariantResult(
            identifier, "error", "A channel receiver is outside the grid or leaves the sea",
            {"invalid_receiver_count": int(invalid.sum())},
            _first_location(invalid.reshape(shape)))
    from .sphere import Grid
    area = np.broadcast_to(Grid(shape[1], shape[0], radius_km).cell_area_km2, shape).reshape(-1)
    replay = np.where(land, area, 0.)
    active = receiver >= 0
    indegree = np.bincount(receiver[active], minlength=n)
    ready = np.flatnonzero(indegree == 0).tolist()
    visited = 0
    while ready:
        cell = ready.pop()
        visited += 1
        target = receiver[cell]
        if target >= 0:
            replay[target] += replay[cell]
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(int(target))
    if visited != n:
        return InvariantResult(
            identifier, "error", "Saved channel receivers contain a cycle",
            {"blocked_cell_count": int(n - visited)},
            _first_location((indegree > 0).reshape(shape)))
    expected = replay.copy()
    from .analysis import cells_by_label
    lakes, grouped, bounds = cells_by_label(lake)
    first = int(np.searchsorted(lakes, 0))
    lakes = lakes[first:]
    for index in range(first, first + lakes.size):
        cells = grouped[bounds[index]:bounds[index + 1]]
        flowing = bool((receiver[cells] >= 0).any())
        expected[cells] = replay[cells].max() if flowing else replay[cells].sum()
    tolerance = 1e-3 + 1e-6 * np.abs(expected)
    mismatch = np.abs(saved - expected) > tolerance
    relative = np.abs(saved - expected) / np.maximum(np.abs(expected), 1.)
    return InvariantResult(
        identifier, "error" if mismatch.any() else "pass",
        ("Saved drainage area does not add up along the saved channel receivers"
         if mismatch.any() else
         "Saved drainage area is the area gathered along the saved channel receivers"),
        {"cell_count": int(n), "lake_count": int(lakes.size),
         "mismatch_count": int(mismatch.sum()),
         "lake_mismatch_count": int((mismatch & (lake >= 0)).sum()),
         "maximum_relative_error": float(relative.max()) if n else 0.,
         "absolute_tolerance_km2": 1e-3, "relative_tolerance": 1e-6,
         "radius_km": float(radius_km), "source_mask": land_name},
        _first_location(mismatch.reshape(shape)))


def saved_drainage_check(root: Path | str, archive: Mapping[str, Any]) -> InvariantResult:
    """Replay a saved world's drainage area at its own planet radius."""
    from .storage import read_json
    config = read_json(str(Path(root) / "world_config.json"), {}) or {}
    try:
        return drainage_accumulation(archive, radius_km=float(config.get("radius_km") or 6371.))
    except (ValueError, KeyError, TypeError, IndexError) as error:
        return InvariantResult(
            "hydrology.drainage_accumulation", "error",
            "Drainage area cannot be replayed: " + str(error), {})


def discharge_continuity(archive: Mapping[str, Any], graph: Mapping[str, Any]) -> InvariantResult:
    """Discharge never falls down a channel except by a recorded lake loss.

    Season by season, every saved channel step between two dry land cells
    must carry at least as much water downstream as up; a delta's branch
    passes its arm the recorded share and its channel the rest. Water stepping into
    a lake leaves it only across the lake's outlet crest, which must carry
    the recorded overflow; a step onto the crest may fall by no more than
    that lake's recorded evaporation, seepage and storage gain over the year
    (a lake also times its outflow across the seasons), or by those of every
    lake whose outflow leaves across a crest they share. Nothing else loses
    water.
    """
    identifier = "hydrology.discharge_continuity"
    if "channel_receiver" not in archive:
        return InvariantResult(
            identifier, "warning",
            "This older world saved no channel receivers; its discharge cannot be followed downstream",
            {"missing": ["channel_receiver"]})
    model = graph.get("lake_routing") or {}
    seasons = [str(name) for name in graph.get("season_names") or ()]
    keys = [f"discharge_{name}_m3s" for name in seasons]
    if not seasons or not all(key in archive for key in keys):
        keys = ["discharge_mean_m3s"]
    land_name = "hydrology_runoff_source" if "hydrology_runoff_source" in archive else "land"
    missing = [name for name in (*keys, "lake_id", land_name) if name not in archive]
    if missing:
        return InvariantResult(identifier, "error", "Discharge evidence is missing", {"missing": missing})
    receiver = np.asarray(archive["channel_receiver"]).astype(np.int64).reshape(-1)
    n = receiver.size
    q = np.stack([np.asarray(archive[key], dtype=float).reshape(-1) for key in keys])
    lake = np.asarray(archive["lake_id"]).reshape(-1)
    land = np.asarray(archive[land_name], dtype=bool).reshape(-1)
    if q.shape[1] != n or lake.size != n or land.size != n or ((receiver < -1) | (receiver >= n)).any():
        return InvariantResult(identifier, "error", "Discharge and channel receivers do not share one grid", {})
    weights = np.asarray(model.get("season_weights") or [1.], dtype=float)
    seconds = float(model.get("seconds_per_year") or 0.)
    if len(keys) == 1 or weights.size != len(keys) or seconds <= 0:
        weights, seconds = np.ones(1), float(seconds or 1.)
    volume = q * seconds * weights[:, None]
    dry = land & (lake < 0)
    steps = np.flatnonzero(dry & (receiver >= 0))
    steps = steps[dry[receiver[steps]]]
    targets = receiver[steps]
    # A delta's branch sends its arm a recorded share and the rest down its
    # channel: the one place discharge splits, by exact shares.
    keep = np.ones(n)
    arms = []
    for record in model.get("distributary_splits") or []:
        cell, arm, share = int(record["cell"]), int(record["arm"]), float(record["share"])
        if 0 <= cell < n and 0 <= arm < n and 0. < share < 1.:
            keep[cell] = 1. - share
            if dry[cell] and dry[arm]:
                arms.append((cell, arm, share))
    factor = keep[steps]
    if arms:
        steps = np.r_[steps, [cell for cell, _arm, _share in arms]].astype(np.int64)
        targets = np.r_[targets, [arm for _cell, arm, _share in arms]].astype(np.int64)
        factor = np.r_[factor, [share for _cell, _arm, share in arms]]
    up, below = volume[:, steps] * factor[None], volume[:, targets]
    tolerance = 1e-3 + 1e-5 * np.abs(up)
    falls = (below < up - tolerance).any(axis=0)
    # A lake's outlet entry carries what the lake let out, which can be less
    # than what reached its brim by the lake's own evaporation and seepage.
    losses = {}
    for record in graph.get("lakes") or []:
        budget = record.get("annual_water_balance_m3") or {}
        losses[int(record.get("id", -1))] = (float(budget.get("evaporation", 0.)) + float(budget.get("seepage", 0.))
                                             + max(float(budget.get("storage_change", 0.)), 0.))
    # Lakes brimming at one saddle share its crest: each one's outflow leaves
    # across it, and water stepping onto it may be any of theirs (overflow
    # sent to one of them joins its outflow there), so the step may fall by
    # all of their losses.
    leaving = {}
    for record in model.get("transfers") or []:
        cells = record.get("cells") or []
        if len(cells) > 1 and int(record.get("source_lake", -1)) >= 0:
            leaving.setdefault(int(cells[1]), set()).add(int(record["source_lake"]))
        if "joins_at" in record:
            # Overflow that joined a lake at its brim leaves with that lake's
            # outflow across the cell where it joined.
            leaving.setdefault(int(record["joins_at"]), set()).add(int(record.get("receiving_lake", -1)))
    entry_loss = {}
    for item in model.get("outlet_entries") or []:
        cell = int(item.get("cell", -1))
        lakes = leaving.get(cell, set()) | {int(item.get("lake", -1))}
        entry_loss[cell] = sum(losses.get(lake, 0.) for lake in lakes)
    explained = np.zeros(falls.shape, dtype=bool)
    for index in np.flatnonzero(falls):
        # A lake also times its outflow over the year, so across one the
        # year's water is compared, not each season's.
        allowed = entry_loss.get(int(targets[index]))
        fall = float(up[:, index].sum() - below[:, index].sum())
        if allowed is not None and fall <= allowed + float(tolerance[:, index].sum()):
            explained[index] = True
    unexplained = falls & ~explained
    short = []
    for index, record in enumerate(model.get("transfers") or []):
        cells = record.get("cells") or []
        amount = np.asarray(record.get("seasonal_m3") or [], dtype=float)
        if len(cells) < 2 or int(record.get("source_lake", -1)) < 0 or record.get("joins_outflow"):
            # Overflow sent to a lake brimming at the same saddle joins that
            # lake's own outflow, which carries it on.
            continue
        entry = int(cells[1])
        if 0 <= entry < n and dry[entry] and amount.size == len(keys):
            if (volume[:, entry] < amount - (1e-3 + 1e-5 * amount)).any():
                short.append(index)
        elif 0 <= entry < n and dry[entry] and amount.size and len(keys) == 1:
            if volume[0, entry] < amount.sum() * (1. - 1e-5) - 1e-3:
                short.append(index)
    relative = np.where(unexplained, ((up - below) / np.maximum(up, 1.)).max(axis=0), 0.)
    bad = np.zeros(n, dtype=bool)
    bad[steps[unexplained]] = True
    failed = bool(unexplained.any() or short)
    return InvariantResult(
        identifier, "error" if failed else "pass",
        ("Discharge falls along a channel without a recorded loss" if failed else
         "Discharge only grows down the channels, except by recorded lake losses"),
        {"channel_steps": int(steps.size), "falling_steps": int(unexplained.sum()),
         "falls_across_lakes": int(explained.sum()), "overflow_entries_short": short[:20],
         "largest_relative_fall": float(relative.max()) if relative.size else 0.,
         "seasons": [key[len("discharge_"):-len("_m3s")] for key in keys],
         "absolute_tolerance_m3": 1e-3, "relative_tolerance": 1e-5},
        _first_location(bad.reshape(np.asarray(archive["channel_receiver"]).shape)))


def saved_discharge_check(root: Path | str, archive: Mapping[str, Any]) -> InvariantResult:
    """Follow a saved world's discharge down its saved channel receivers."""
    from .storage import read_json
    try:
        graph = read_json(str(Path(root) / "hydrology_graph.json"), {}) or {}
        return discharge_continuity(archive, graph)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        return InvariantResult(
            "hydrology.discharge_continuity", "error",
            "Discharge cannot be followed downstream: " + str(error), {})


def _cell_of(value: Any) -> int:
    """Read a saved cell reference that may be an index or a location record."""

    if value is None:
        return -1
    if isinstance(value, Mapping):
        value = value.get("cell", -1)
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def basin_outlet_consistency(graph: Mapping[str, Any]) -> InvariantResult:
    """Require known basin terminals and outlet/openness agreement for lakes."""

    basins = graph.get("drainage_basins") or []
    lakes = graph.get("lakes") or []
    unknown = [row.get("terminal_kind") for row in basins
               if str(row.get("terminal_kind") or "") not in KNOWN_BASIN_TERMINALS]
    loops = sum(1 for row in basins if row.get("terminal_kind") == "loop")
    reach_result = reach_graph_consistency(graph)
    open_without_outlet = [
        row.get("id") for row in lakes
        if row.get("hydrologically_open") and _cell_of(row.get("outlet")) < 0]
    closed_with_outlet = [
        row.get("id") for row in lakes
        if not row.get("hydrologically_open") and _cell_of(row.get("outlet")) >= 0]
    evidence = {
        "basin_count": len(basins), "lake_count": len(lakes),
        "unknown_terminal_count": len(unknown), "loop_terminal_count": loops,
        "open_lakes_without_outlet": open_without_outlet[:20],
        "closed_lakes_with_outlet": closed_with_outlet[:20],
    }
    evidence["reach_graph"] = reach_result.evidence
    if unknown or open_without_outlet or closed_with_outlet:
        return InvariantResult(
            "hydrology.basin_outlets", "error",
            "Basin terminals or lake outlets disagree with lake openness",
            evidence)
    if reach_result.status == "error":
        return InvariantResult(
            "hydrology.basin_outlets", "error",
            "The saved river reach graph is not a downstream tree",
            evidence)
    if loops:
        return InvariantResult(
            "hydrology.basin_outlets", "warning",
            f"{loops} basin(s) terminate in a routing loop",
            evidence)
    if not basins and not lakes:
        return InvariantResult(
            "hydrology.basin_outlets", "warning",
            "No hydrology graph basins or lakes were saved", evidence)
    return InvariantResult(
        "hydrology.basin_outlets", "pass",
        "Basin terminals are known and lake outlets agree with openness",
        evidence)


def reach_graph_consistency(graph: Mapping[str, Any]) -> InvariantResult:
    """Require saved river reaches to form an in-range, acyclic downstream graph."""

    reaches = graph.get("river_reaches") or []
    if not reaches:
        return InvariantResult(
            "hydrology.reach_graph", "warning", "No river reaches were saved",
            {"reach_count": 0})
    positions = {int(row.get("id", index)): index
                 for index, row in enumerate(reaches)}
    receivers = np.full(len(reaches), -1, dtype=np.int64)
    invalid = 0
    for index, row in enumerate(reaches):
        downstream = row.get("downstream_reach")
        if downstream is None or int(downstream) < 0:
            continue
        target = positions.get(int(downstream))
        if target is None:
            invalid += 1
            continue
        receivers[index] = target
    if invalid:
        return InvariantResult(
            "hydrology.reach_graph", "error",
            "A reach points downstream to a reach that was not saved",
            {"reach_count": len(reaches), "invalid_downstream_count": invalid})
    result = downstream_graph(receivers)
    return InvariantResult(
        "hydrology.reach_graph", result.status,
        ("The river reach graph is acyclic" if result.status == "pass"
         else "The river reach graph contains a cycle"),
        {"reach_count": len(reaches), **dict(result.evidence)}, result.location)


def _settlement_key(row: Mapping[str, Any]) -> str:
    return f"cell:{int(row.get('index', -1))}"


def settlement_route_graph(atlas_source: Mapping[str, Any], *,
                           width: int | None = None) -> tuple[list[str], list[tuple[str, str]]]:
    """Build the Travel-facing settlement graph from saved roads and lanes."""

    civilization = atlas_source.get("civilization") or {}
    settlement = atlas_source.get("settlement") or {}
    network = [*(civilization.get("cradles") or []),
               *(civilization.get("secondary") or [])]
    nodes = [_settlement_key(row) for row in network if "index" in row]
    # The graph is the major-settlement network. A road that ends at a town
    # is a spur off it, not a lane between two of its nodes; matching
    # endpoints against towns produced edges naming settlements the graph
    # never held, reported as "unsaved" when they were saved all along.
    by_cell = {}
    for row in network:
        if "row" in row and "col" in row and "index" in row:
            by_cell[(int(row["row"]), int(row["col"]))] = _settlement_key(row)
    edges: list[tuple[str, str]] = []
    for lane in settlement.get("sea_lane_ends") or []:
        if isinstance(lane, (list, tuple)) and len(lane) >= 2 and all(
                isinstance(end, Mapping) for end in lane[:2]):
            edges.append((_settlement_key(lane[0]), _settlement_key(lane[1])))

    def nearest(cell: Sequence[int]) -> str | None:
        row, col = int(cell[0]), int(cell[1])
        for radius in range(0, 4):
            for d_row in range(-radius, radius + 1):
                for d_col in range(-radius, radius + 1):
                    key = by_cell.get((row + d_row, (col + d_col) % width
                                       if width else col + d_col))
                    if key is not None:
                        return key
        return None

    for road in settlement.get("roads") or []:
        if not isinstance(road, (list, tuple)) or len(road) < 2:
            continue
        start, end = nearest(road[0]), nearest(road[-1])
        if start and end and start != end:
            edges.append((start, end))
    return nodes, edges


def settlement_reachability(atlas_source: Mapping[str, Any], *,
                            width: int | None = None) -> InvariantResult:
    """Describe the saved road/sea-lane network among major settlements.

    Worlds legitimately contain several landmasses without lanes between
    them, so a split network is a warning with its component structure, not
    a failure.  Edges that name unsaved settlements are the only error.
    """

    nodes, edges = settlement_route_graph(atlas_source, width=width)
    town_count = len((atlas_source.get("civilization") or {}).get("towns") or [])
    result = _network_reachability(nodes, edges, town_count=town_count)
    from dataclasses import replace
    return replace(result, evidence={**result.evidence, "source": "atlas_source.json",
        "endpoint_basis": "legacy_inferred",
        "scope": "Major settlements only; older road endpoints are inferred within three raster cells. Towns and railways are not assessed."})


def recorded_settlement_reachability(source: Mapping[str, Any], *,
                                     shape: tuple[int, int] | None = None) -> InvariantResult:
    """All named settlements, with only recorded endpoint identities as edges."""
    from dataclasses import replace
    from types import SimpleNamespace
    from .transport_facts import transport_records, validate_transport_source
    validate_transport_source(source)
    grid = source["grid"]
    if shape is not None and tuple(shape) != (grid["height"], grid["width"]):
        raise ValueError("Saved transport grid differs from the numerical archive")
    names = source["names"]
    nodes = sorted((names.get("cities") or {}).keys())
    records = transport_records(SimpleNamespace(**source["settlement"]), names,
                                grid=SimpleNamespace(w=grid["width"], h=grid["height"],
                                                     radius_km=grid["radius_km"]))
    edges = [tuple(row["endpoints"]) for row in records
             if len(row["endpoints"]) == 2 and all(row["endpoints"])
             and row["endpoints"][0] != row["endpoints"][1]]
    result = _network_reachability(nodes, edges, recorded=True)
    linked = {endpoint for edge in edges for endpoint in edge}
    towns = {node for node in nodes if node.startswith("t")}
    return replace(result, evidence={**result.evidence,
        "towns_off_network": len(towns - linked),
        "town_count_basis": "Named town identities with no recorded inter-settlement link",
        "unassigned_paths": sum(not row["connection_known"] for row in records),
        "source": "transport_source.json", "endpoint_basis": "recorded",
        "scope": "All named settlements and recorded roads, sea lanes and railways; off-road movement is not assessed."})


def _network_reachability(nodes, edges, *, town_count=0, recorded=False):
    subject = "Named settlements" if recorded else "Major settlements"
    modes = "road/sea-lane/rail" if recorded else "road/sea-lane"
    if not nodes:
        return InvariantResult(
            "routes.connectivity", "error" if edges else "warning",
            "No settlements were saved in the transport source" if recorded else "No settlements were saved in the atlas source",
            {"node_count": 0, "edge_count": len(edges), "invalid_edges": edges[:20],
             "towns_off_network": town_count})
    parent = {node: node for node in nodes}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    invalid_edges = []
    degree = {node: 0 for node in nodes}
    for left, right in edges:
        if left not in parent or right not in parent:
            invalid_edges.append((left, right))
            continue
        degree[left] += 1
        degree[right] += 1
        parent[find(left)] = find(right)
    components: dict[str, int] = {}
    for node in nodes:
        root = find(node)
        components[root] = components.get(root, 0) + 1
    largest = max(components.values())
    isolated = sum(1 for node in nodes if degree[node] == 0)
    evidence = {
        "node_count": len(nodes), "edge_count": len(edges),
        "component_count": len(components),
        "largest_component_share": largest / len(nodes),
        "isolated_count": isolated,
        "invalid_edges": invalid_edges[:20],
        "towns_off_network": town_count,
    }
    if invalid_edges:
        return InvariantResult(
            "routes.connectivity", "error",
            "A recorded route names a settlement that was not saved" if recorded else "A saved road or sea lane names a settlement that was not saved",
            evidence)
    if len(components) > 1:
        return InvariantResult(
            "routes.connectivity", "warning",
            f"{subject} form {len(components)} separate {modes} "
            f"networks ({isolated} with no link); Travel still solves "
            "cross-country routes",
            evidence)
    return InvariantResult(
        "routes.connectivity", "pass",
        "One settlement is saved; no inter-settlement connection is needed" if len(nodes) == 1 else
        "Every named settlement is linked by a recorded route" if recorded else
        "Every major settlement is linked by road or sea lane", evidence)


def _json_check(path: Path, checker) -> InvariantResult:
    """A malformed sidecar is a failed check, not a crashed validation command."""
    from .manifest import load_json
    try:
        value = load_json(path)
        if not isinstance(value, dict):
            raise ValueError("expected an object")
        return checker(value)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        return InvariantResult(
            f"companion.{path.stem}", "error", f"Invalid saved evidence: {path.name}",
            {"file": path.name, "reason": str(error)})


#: The saved documents the checks share, each parsed once and read-only:
#: a dozen checks read the summary and the hydrology graph (12 MB and 4 MB
#: at Quick), and parsing each again cost a rebuild's checks 0.6 s.
SHARED_CHECK_DOCUMENTS = ("world_summary.json", "hydrology_graph.json")


def publication_checks(world_dir: Path | str) -> dict[str, Any]:
    """Validate during publication, which may refresh disposable field results.

    Ordinary inspection remains read-only, even if no cache exists. Keep the
    public validator as the shared boundary for diagnostics and failure hooks.
    Context-local permission cannot leak into concurrent inspection requests.
    """
    token = _PUBLISHING_CHECKS.set(True)
    try:
        return validate_saved_world(world_dir)
    finally:
        _PUBLISHING_CHECKS.reset(token)


def validate_saved_world(world_dir: Path | str) -> dict[str, Any]:
    """Validate a saved world directory: archive, moisture, hydrology, routes."""

    from .manifest import shared_reads
    from .publication_cache import read_only_results
    # Economic validation may regenerate market decisions too. Its nested
    # cache readers must respect the same read-only inspection boundary.
    writes = nullcontext() if _PUBLISHING_CHECKS.get() else read_only_results()
    with shared_reads(SHARED_CHECK_DOCUMENTS, frozen=True), writes:
        return _validate_saved_world(world_dir)


def _validate_saved_world(world_dir: Path | str) -> dict[str, Any]:
    return _story_checks(world_dir, _ground_checks(world_dir))


@contextmanager
def _publication_reads():
    from .manifest import shared_reads
    token = _PUBLISHING_CHECKS.set(True)
    try:
        with shared_reads(SHARED_CHECK_DOCUMENTS, frozen=True):
            yield
    finally:
        _PUBLISHING_CHECKS.reset(token)


#: What the ground half does not read: files a build writes, or writes
#: again, after its ground is saved.
STORY_FILES = frozenset({
    "world_summary.json", "world_lore.json", "world_lore.generated.json", "overrides.json",
    "settlement-goods.json", "market-local-goods.json", "deposits.json", "provinces.json",
    "provinces.npz", "divisions.json", "divisions.npz", "archive-field-checks.json",
    "world.json", "publication_state.json", ".cartovox-edit-session.json", "name_choices.json",
    "name_registry.json", "name_sites.json", "world_names.generated.json",
    "world_naming_baseline.json"})


def _ground_stamps(root: Path) -> dict[str, tuple]:
    from .freshness import stat_stamp
    return {path.name: stat_stamp(path) for path in root.iterdir()
            if path.suffix in (".json", ".npz", ".geojson") and path.name not in STORY_FILES
            # Another writer's file before it has its name; under that name
            # it is stamped, and changes the stamp there.
            and not path.name.startswith(".tmp-")}


def publication_ground_checks(world_dir: Path | str) -> dict[str, Any]:
    """The half of :func:`publication_checks` that reads the saved ground.

    A local rebuild asks for it as soon as the archive and the documents
    beside it are written, in another process, while it prices the markets.
    The files' stamps go with the answer: :func:`publication_story_checks`
    takes it only while they are the files on disk.
    """
    root = Path(world_dir)
    before = _ground_stamps(root)
    with _publication_reads():
        ground = _ground_checks(root)
    return {"ground": ground, "files": before if before == _ground_stamps(root) else None}


def publication_story_checks(world_dir: Path | str, early: Mapping[str, Any] | None,
                             rows: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """:func:`publication_checks`, finishing a ground half read earlier.

    ``rows`` holds calls for story checks another process is making, by the
    names :data:`STORY_CHECKS` gives them. Anything about the ground's files
    that changed since sends the whole world back through both halves.
    """
    root = Path(world_dir)
    if not early or early["files"] is None or early["files"] != _ground_stamps(root):
        return publication_checks(root)
    with _publication_reads():
        report = _story_checks(root, early["ground"], rows)
    # An error is the finished world's to answer for, read whole.
    return report if report.get("integrity_passed", report["passed"]) else publication_checks(root)


def _check_coupling(root: Path) -> InvariantResult:
    from .climate_coupling import saved_check as saved_climate_coupling_check
    with np.load(root / "world_data.npz", allow_pickle=False) as archive_file:
        return saved_climate_coupling_check(root, _ArchiveReads(archive_file))


def _check_routes(root: Path) -> InvariantResult:
    from .transport_integrity import saved_route_ground_check
    with np.load(root / "world_data.npz", allow_pickle=False) as archive_file:
        return saved_route_ground_check(root, _ArchiveReads(archive_file))


def _check_metrics(root: Path) -> InvariantResult:
    from .hydrology_metrics import hydrology_metrics
    try:
        measured = hydrology_metrics(root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        return InvariantResult(
            "hydrology.metrics", "warning",
            f"Hydrology metrics could not be measured: {error}", {})
    diagnosis = measured["diagnosis"]
    return InvariantResult(
        "hydrology.metrics", "warning" if diagnosis else "pass",
        (f"{len(diagnosis)} hydrology metric(s) sit outside their "
         "broad Earth-like band; see the named pipeline stages"
         if diagnosis else
         "Every measured hydrology metric sits inside its broad band"),
        {"metrics": measured["metrics"],
         "reference_ranges": measured["reference_ranges"],
         "diagnosis": diagnosis, "scope": measured["scope"]})


def _check_lore(root: Path) -> InvariantResult:
    from .lore_evidence import check_saved_lore
    return check_saved_lore(root)


def _check_economy(root: Path) -> InvariantResult:
    from .economic_validation import check_saved_economy
    return check_saved_economy(root)


def _check_military(root: Path) -> InvariantResult:
    from .military_validation import check_saved_military
    return check_saved_military(root)


#: The checks that read the finished summary. The first three (the climate's
#: own evidence in it, where the roads' towns stand, the rivers' measures)
#: are listed among the ground's; the story's follow in the report's order.
STORY_CHECKS = {"coupling": _check_coupling, "routes": _check_routes, "metrics": _check_metrics,
                "lore": _check_lore, "economy": _check_economy, "military": _check_military}
#: Those of them that read the lore too, and are not asked of a world without.
LORE_CHECKS = ("lore", "economy", "military")


def publication_story_check(world_dir: Path | str, name: str, references=None) -> InvariantResult:
    """One of :data:`STORY_CHECKS`, in a process of its own. ``references``
    are the population answers this publication worked out: as in its own
    process, one stands only for the ground its fingerprint is of."""
    from .population import publication_references
    with _publication_reads(), publication_references(references):
        return STORY_CHECKS[name](Path(world_dir))


def _ground_checks(world_dir: Path | str) -> dict[str, Any]:
    """The checks of the archive and the documents written with it, and
    where among them the ones that need the finished summary belong."""
    from .manifest import load_json

    root = Path(world_dir)
    archive_path = root / "world_data.npz"
    if not archive_path.is_file():
        raise FileNotFoundError(f"{archive_path} is missing")
    report = validate_saved_archive(archive_path, cache_results=_PUBLISHING_CHECKS.get())
    report.update(kind="atlas-saved-world-invariants", world_dir=str(root))
    # Do not feed rejected shapes, dtypes, or unreadable members into dependent
    # diagnostics. Their failures would obscure the actionable archive error.
    if not report["passed"]:
        return {"report": report, "checks": None}
    checks: list[InvariantResult] = []
    invalid_companions = set()
    from .datum_migration_validation import saved_check as saved_datum_migration_check
    datum_migration = saved_datum_migration_check(root)
    if datum_migration is not None:
        checks.append(datum_migration)
    if report["archive_schema_version"] is not None:
        companions = REQUIRED_V2_COMPANIONS if report["archive_schema_version"] == 2 else REQUIRED_V1_COMPANIONS
        for filename in companions:
            path = root / filename
            try:
                contents = load_json(path)
                if not isinstance(contents, dict) or not contents:
                    raise ValueError("expected a nonempty object")
            except (OSError, ValueError) as error:
                invalid_companions.add(filename)
                checks.append(InvariantResult(
                    f"companion.{path.stem}", "error",
                    f"Required simulation evidence is missing or unreadable: {filename}",
                    {"file": filename, "reason": str(error)}))
    with np.load(archive_path, allow_pickle=False) as archive_file:
        archive = _ArchiveReads(archive_file)
        names = set(archive.files)
        if report["archive_schema_version"] is None and "moisture_provenance_schema" in names:
            if not (root / "moisture_provenance.json").is_file():
                checks.append(InvariantResult(
                    "companion.moisture_provenance", "error",
                    "The archive declares moisture provenance but its report is missing",
                    {"file": "moisture_provenance.json"}))
        if all(name in names for name in MOISTURE_SOURCE_FIELDS) and (
                "precip_annual" in names):
            checks.append(moisture_source_closure(
                archive["precip_annual"],
                {name: archive[name] for name in MOISTURE_SOURCE_FIELDS}))
        else:
            checks.append(InvariantResult(
                "budget.moisture_sources", "warning",
                "This world predates moisture provenance; the legacy "
                "ocean-fetch diagnostic applies (legacy_ocean_fetch)",
                {"method": "legacy_ocean_fetch"}))
        checks.extend(saved_hydrology_checks(archive))
        checks.append(saved_drainage_check(root, archive))
        checks.append(saved_discharge_check(root, archive))
        from .surface_liquid_validation import saved_check as saved_liquid_source_check
        liquid_source = saved_liquid_source_check(root, archive)
        if liquid_source is not None:
            checks.append(liquid_source)
        from .groundwater_validation import saved_check as saved_groundwater_source_check
        groundwater_source = saved_groundwater_source_check(root, archive)
        if groundwater_source is not None:
            checks.append(groundwater_source)
        from .lake_validation import saved_check as saved_lake_flux_check
        checks.append(saved_lake_flux_check(root, archive))
        from .terrain_metrics import saved_check as saved_ground_slope_check
        checks.append(saved_ground_slope_check(root, archive))
        from .conditioning_validation import saved_check as saved_conditioning_check
        checks.append(saved_conditioning_check(root, archive))
        # A name stands for a check that reads the finished summary, here in
        # the report's order; :func:`_story_checks` fills its row in.
        checks.append("coupling")
        from .drainage_validation import saved_checks as saved_drainage_checks
        checks.extend(saved_drainage_checks(root, archive))
        from .channel_validation import channel_height_check
        graph_path = root / "hydrology_graph.json"
        if graph_path.is_file() and graph_path.name not in invalid_companions:
            checks.append(_json_check(graph_path, lambda graph: channel_height_check(
                archive["elevation"], archive["land"],
                archive["lake"] if "lake" in names else None,
                graph.get("river_reaches") or [])))
        checks.append("routes")
        shape = tuple(archive["elevation"].shape) if "elevation" in names else None
        width = shape[1] if shape else None
    provenance_path = root / "moisture_provenance.json"
    if provenance_path.is_file() and provenance_path.name not in invalid_companions:
        checks.append(_json_check(provenance_path, moisture_budget_from_provenance))
    graph_path = root / "hydrology_graph.json"
    if graph_path.is_file() and graph_path.name not in invalid_companions:
        checks.append(_json_check(graph_path, basin_outlet_consistency))
    elif not graph_path.is_file():
        checks.append(InvariantResult(
            "hydrology.basin_outlets", "warning",
            "No hydrology graph was saved", {"basin_count": 0}))
    checks.append("metrics")
    source_path = root / "atlas_source.json"
    transport_path = root / "transport_source.json"
    if transport_path.is_file():
        checks.append(_json_check(transport_path, lambda source: recorded_settlement_reachability(source, shape=shape)))
    elif source_path.is_file():
        checks.append(_json_check(source_path, lambda source: settlement_reachability(source, width=width)))
    else:
        checks.append(InvariantResult(
            "routes.connectivity", "warning",
            "No atlas source was saved, so the settlement graph is unknown",
            {"node_count": 0, "edge_count": 0}))
    return {"report": report, "checks": checks}


def _story_checks(world_dir: Path | str, ground: Mapping[str, Any],
                  rows: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The checks of the summary, the lore, the markets and the armies,
    added to the ground's: the whole report."""
    root = Path(world_dir)
    report = ground["report"]
    if ground["checks"] is None:
        return report
    asked = [name for name in ground["checks"] if isinstance(name, str)]
    if (root / "world_lore.json").is_file():
        asked.extend(LORE_CHECKS)
    here = {name: STORY_CHECKS[name](root) for name in asked if name not in (rows or {})}
    found = {name: here[name] if name in here else rows[name]() for name in asked}
    checks: list[InvariantResult] = [found.pop(row) if isinstance(row, str) else row
                                     for row in ground["checks"]]
    checks.extend(found.values())
    payload = report["checks"] + [result.to_dict() for result in checks]
    errors = [row for row in payload if row["status"] == "error"]
    physical = [row for row in errors
                if row["id"] == "hydrology.dry_channel_heights"
                and row["evidence"].get("failure_kind") == "physical_contradiction"]
    return {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "archive_schema_version": report["archive_schema_version"],
        "kind": "atlas-saved-world-invariants",
        "world_dir": str(root),
        "checks": payload,
        "counts": {
            status: sum(row["status"] == status for row in payload)
            for status in ("pass", "warning", "error")
        },
        "passed": all(row["status"] != "error" for row in payload),
        # Saving inspectable proxy results and qualifying coherent physical
        # results are separate gates. Malformed channel evidence remains an
        # integrity error; a measured dry climb remains a scientific failure.
        "integrity_passed": len(errors) == len(physical),
        "dry_channel_consistency_passed": next(
            (True if row["status"] == "pass" else False if row["status"] == "error" else None
             for row in payload if row["id"] == "hydrology.dry_channel_heights"), None),
    }
