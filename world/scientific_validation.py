"""Actionable scientific invariants for synthetic and saved Atlas worlds."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np


VALIDATION_SCHEMA_VERSION = 1
SIMULATION_STATE_FILES = (
    "world_data.npz", "world_config.json", "hydrology_graph.json",
    "tectonic_provenance.json", "orbital_provenance.json",
)
FIELD_CONTRACTS = {
    "elevation": {"units": "m", "minimum": -30000.0, "maximum": 30000.0},
    "land": {"units": "boolean"},
    "temp_annual": {"units": "degC", "minimum": -150.0, "maximum": 100.0},
    "temp_warmest": {"units": "degC", "minimum": -150.0, "maximum": 110.0},
    "temp_coldest": {"units": "degC", "minimum": -170.0, "maximum": 100.0},
    "precip_annual": {"units": "mm/year", "minimum": 0.0, "maximum": 40000.0},
    "aridity": {"units": "index", "minimum": 0.0, "maximum": 20.0},
    "runoff_annual_mm": {"units": "mm/year", "minimum": 0.0,
                         "maximum": 100000.0},
    "flow_angle_rad": {"units": "radian", "minimum": 0.0,
                       "maximum": float(2.0 * np.pi)},
    "soil_fertility": {"units": "fraction", "minimum": 0.0, "maximum": 1.0},
    "resource_prospectivity": {"units": "fraction", "minimum": 0.0,
                               "maximum": 1.0},
    "glacial_intensity": {"units": "fraction", "minimum": 0.0,
                          "maximum": 1.0},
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
    if len(point) == 1:
        return {"index": int(point[0])}
    return {"row": int(point[-2]), "column": int(point[-1])}


def array_contract(name: str, values: np.ndarray, *, shape: tuple[int, ...],
                   units: str, minimum: float | None = None,
                   maximum: float | None = None) -> InvariantResult:
    """Check declared shape, units, finiteness, and inclusive bounds."""

    array = np.asarray(values)
    if array.shape != shape:
        return InvariantResult(
            f"array.{name}", "error",
            f"{name} has shape {array.shape}, expected {shape}",
            {"units": units, "shape": list(array.shape),
             "expected_shape": list(shape)})
    if not (np.issubdtype(array.dtype, np.number)
            or np.issubdtype(array.dtype, np.bool_)):
        return InvariantResult(
            f"array.{name}", "error", f"{name} is not numeric or boolean",
            {"units": units, "dtype": str(array.dtype)})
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
            if target == node:
                break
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


def validate_saved_archive(path: Path | str) -> dict[str, Any]:
    """Validate required saved fields and core climate ordering."""

    results = []
    with np.load(path, allow_pickle=False) as archive:
        missing = [name for name in REQUIRED_SAVED_FIELDS if name not in archive]
        if missing:
            results.append(InvariantResult(
                "archive.required_fields", "error",
                "The saved field archive is incomplete", {"missing": missing}))
        else:
            results.append(InvariantResult(
                "archive.required_fields", "pass",
                "All required saved fields are present", {"missing": []}))
        shape = tuple(np.asarray(archive["elevation"]).shape) \
            if "elevation" in archive else ()
        for name, contract in FIELD_CONTRACTS.items():
            if name not in archive or not shape:
                continue
            results.append(array_contract(
                name, archive[name], shape=shape, **contract))
        seasonal = {name: archive[name] for name in (
            "temp_warmest", "temp_annual", "temp_coldest") if name in archive}
        if len(seasonal) == 3:
            results.append(seasonal_temperature_order(
                seasonal["temp_warmest"], seasonal["temp_annual"],
                seasonal["temp_coldest"]))
    payload = [result.to_dict() for result in results]
    return {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "kind": "atlas-saved-scientific-invariants",
        "checks": payload,
        "counts": {
            status: sum(row["status"] == status for row in payload)
            for status in ("pass", "warning", "error")
        },
        "passed": all(row["status"] != "error" for row in payload),
    }
