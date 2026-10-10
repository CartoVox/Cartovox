"""Generated JSON reports must be written, read, and deliberately shared.

The raster expression matrix catches arrays stranded in ``world_data.npz``.
This companion contract covers the physical and diagnostic JSON sidecars that
generation writes beside it.  ``physiography.json`` reached production with an
API and search records but no page; a new sidecar must not repeat that path.
"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

from world.scientific_export import _METADATA_FILES


ROOT = Path(__file__).resolve().parents[1]

WRITER_SCOPES = (
    # A new world and a rebuild are written by one pipeline (world.override).
    ("world/override.py", None),
    ("world/hydrology_export.py", "write_hydrology_graph"),
    ("world/orbit.py", "write_orbital_provenance"),
    ("world/tectonic_provenance.py", "write_tectonic_provenance"),
    # write_simulation_health builds and hands over; this one writes.
    ("world/health.py", "finish_simulation_health"),
    ("world/naming.py", "write_name_registry"),
    # Every path that finishes a world writes its settings through this one.
    ("world/config.py", "write_world_config"),
)

# JSON written by the build but outside this matrix's generated physical-report
# scope.  Reasons make narrowing the scanner reviewable rather than implicit.
GENERATION_JSON_EXCLUSIONS = {
    "world_config.json": "the authoritative resolved simulation recipe",
    "world_summary.json": "the core world summary and generated names",
    "tectonic_intent.json": "author-entered tectonic intent, not a report",
    "nation_brief_report.json": "a report about author-entered brief choices",
    "overrides.json": "the author's own edit list, written back at the commit point",
    "terrain_import.json": "the report of an author's imported map, only for imported worlds",
}


def _scope(relative_path: str, function_name: str | None):
    tree = ast.parse((ROOT / relative_path).read_text(encoding="utf-8"))
    if function_name is None:
        return tree, tree
    functions = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == function_name
    ]
    if len(functions) != 1:
        raise AssertionError(
            f"{relative_path} has {len(functions)} {function_name} functions")
    return tree, functions[0]


def _json_names(node: ast.AST, variables: dict[str, set[str]]) -> set[str]:
    names = set()
    for part in ast.walk(node):
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            names.update(os.path.basename(match) for match in re.findall(
                r"[A-Za-z0-9_.-]+\.json", part.value))
        elif isinstance(part, ast.Name):
            names.update(variables.get(part.id, ()))
    return names


def _written_json_files(relative_path: str,
                        function_name: str | None = None) -> set[str]:
    module, scope = _scope(relative_path, function_name)
    variables: dict[str, set[str]] = {}
    # Resolve local ``path = os.path.join(..., "report.json")`` variables
    # before inspecting writes.  A small fixed-point handles one alias layer.
    for _ in range(2):
        for node in ast.walk(module):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if node.value is None:
                continue
            names = _json_names(node.value, variables)
            for target in targets:
                if isinstance(target, ast.Name) and names:
                    variables.setdefault(target.id, set()).update(names)

    written = set()
    for node in ast.walk(scope):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        if isinstance(node.func, ast.Name):
            function = node.func.id
        elif isinstance(node.func, ast.Attribute):
            function = node.func.attr
        else:
            continue
        if function not in {"atomic_write_json", "_write_json"}:
            continue
        written.update(_json_names(node.args[0], variables))
    return written


DISCOVERED_GENERATED_JSON = frozenset().union(*(
    _written_json_files(path, function) for path, function in WRITER_SCOPES))


# Every report names its writer. A new world is built by the rebuild's own
# pipeline (world/override.py), so one call site serves both. Direct sidecars
# use the filename marker; shared helpers use the function that owns the
# filename.
PRODUCER_EVIDENCE = {
    "terrain_datum_migration.json": (
        ("world/override.py", "terrain_datum_migration.json"),),
    "climate_coupling.json": (
        ("world/override.py", "climate_coupling.json"),),
    "physiography.json": (
        ("world/override.py", "physiography.json"),),
    "aquifers.json": (
        ("world/override.py", "aquifers.json"),),
    "domestication.json": (
        ("world/override.py", "domestication.json"),),
    "hydrology_graph.json": (
        ("world/hydrology_export.py", "hydrology_graph.json"),
        ("world/override.py", "write_hydrology_graph")),
    "orbital_forcing.json": (
        ("world/orbit.py", "orbital_forcing.json"),
        ("world/override.py", "write_orbital_provenance")),
    "tectonic_provenance.json": (
        ("world/tectonic_provenance.py", "tectonic_provenance.json"),
        ("world/override.py", "write_tectonic_provenance")),
    "simulation_health.json": (
        ("world/health.py", "simulation_health.json"),
        ("world/override.py", "finish_simulation_health")),
    "name_registry.json": (
        ("world/naming.py", "name_registry.json"),
        ("world/override.py", "write_name_registry")),
}


PRODUCT_EVIDENCE = {
    "terrain_datum_migration.json": {
        "saved world validation": ("world/scientific_validation.py", "saved_datum_migration_check"),
        "publication integrity": ("world/publication.py", "terrain_datum_migration.json"),
    },
    "climate_coupling.json": {
        "saved world validation": ("world/scientific_validation.py", "saved_climate_coupling_check"),
    },
    "physiography.json": {
        "api:physiography": ("studio_routes/world_reference_reads.py", "physiography.json"),
        "cell inspector": ("world/cell_inspector.py", "physiography.json"),
        "codex:lands": ("world/codex.py", "physiography.json"),
        "map:natural_regions": ("world/dynamic_map_controls.py", "physiography.json"),
        "search:lands": ("world/search_index.py", "physiography.json"),
    },
    "aquifers.json": {
        "api:aquifers": ("studio_routes/world_reference_reads.py", "aquifers.json"),
        "cell inspector": ("world/cell_inspector.py", "aquifers.json"),
        "map:groundwater": ("world/dynamic_map_controls.py", "aquifers.json"),
        "search:aquifers": ("world/search_index.py", "aquifers.json"),
    },
    "domestication.json": {
        "api:domestication": ("studio_routes/world_reference_reads.py", "domestication.json"),
        "cell inspector": ("world/cell_inspector.py", "domestication.json"),
        "map:domestication": ("world/dynamic_map_controls.py", "domestication.json"),
        "search:domestication": ("world/search_index.py", "domestication.json"),
    },
    "hydrology_graph.json": {
        "saved river redraw": ("world/upsample.py", "hydrology_graph.json"),
    },
    "orbital_forcing.json": {
        "climate review": ("world/climate_lab.py", "orbital_forcing.json"),
        "download:orbital provenance": (
            "web/map-exports.js", "orbital_forcing.json"),
    },
    "tectonic_provenance.json": {
        "download:tectonic provenance": (
            "web/map-exports.js", "tectonic_provenance.json"),
        "simulation health": ("world/health.py", "tectonic_provenance.json"),
    },
    "simulation_health.json": {
        "download:simulation health": (
            "web/map-exports.js", "simulation_health"),
        "health dashboard": ("studio_routes/world_reference_reads.py",
                             "load_or_build_simulation_health"),
    },
    "name_registry.json": {
        "api:names": ("studio_routes/world_reference_reads.py", "name_registry.json"),
        "naming studio": ("web/codex-content.js", "generateNamingStudio"),
    },
}

INTERNAL = {}

SIDECAR_MATRIX = {
    filename: {
        "scientific_export": filename in _METADATA_FILES,
        "product_surfaces": tuple(sorted(PRODUCT_EVIDENCE[filename])),
    }
    for filename in PRODUCER_EVIDENCE
}


def _unexpressed(filenames) -> list[str]:
    return sorted(
        filename for filename in filenames
        if filename not in _METADATA_FILES
        and filename not in PRODUCT_EVIDENCE
        and filename not in INTERNAL)


def test_source_scanner_and_matrix_cover_the_same_generated_sidecars():
    discovered_reports = (
        set(DISCOVERED_GENERATED_JSON) - set(GENERATION_JSON_EXCLUSIONS))
    assert discovered_reports == set(SIDECAR_MATRIX)
    assert set(GENERATION_JSON_EXCLUSIONS) <= set(DISCOVERED_GENERATED_JSON)
    assert all(len(reason) >= 25
               for reason in GENERATION_JSON_EXCLUSIONS.values())


def test_every_sidecar_is_written_by_build_and_resimulation():
    for filename, evidence in PRODUCER_EVIDENCE.items():
        assert "world/override.py" in dict(evidence), filename
        for relative_path, marker in evidence:
            source = (ROOT / relative_path).read_text(encoding="utf-8")
            assert marker in source, f"{filename}: missing {marker} in {relative_path}"
    # And a new world is built by that pipeline, not a copy of it.
    build = (ROOT / "generate.py").read_text(encoding="utf-8")
    assert "generate_world(" in build and "atomic_write_json" not in build


def test_every_sidecar_records_both_expression_facts():
    assert set(SIDECAR_MATRIX) == set(PRODUCER_EVIDENCE)
    for filename, facts in SIDECAR_MATRIX.items():
        assert set(facts) == {"scientific_export", "product_surfaces"}, filename
        assert isinstance(facts["scientific_export"], bool), filename
        assert isinstance(facts["product_surfaces"], tuple), filename


def test_every_sidecar_is_exported_surfaced_or_declared_internal():
    assert _unexpressed(SIDECAR_MATRIX) == []


def test_every_product_surface_claim_has_source_evidence():
    for filename, surfaces in PRODUCT_EVIDENCE.items():
        assert surfaces, filename
        assert tuple(sorted(surfaces)) == SIDECAR_MATRIX[filename][
            "product_surfaces"]
        for surface, (relative_path, marker) in surfaces.items():
            source = (ROOT / relative_path).read_text(encoding="utf-8")
            assert marker in source, (
                f"{filename}: {surface} is declared but {relative_path} "
                f"does not contain {marker}")


def test_generated_physical_sidecars_ship_with_the_scientific_bundle():
    expected = set(SIDECAR_MATRIX) - {"name_registry.json"}
    assert expected <= set(_METADATA_FILES)
    assert "name_registry.json" not in _METADATA_FILES, (
        "author naming decisions stay outside the scientific privacy boundary")


def test_physiography_has_the_reader_set_that_closed_the_original_gap():
    assert SIDECAR_MATRIX["physiography.json"]["product_surfaces"] == (
        "api:physiography", "cell inspector", "codex:lands",
        "map:natural_regions", "search:lands")


def test_an_injected_sidecar_cannot_pass_unclassified():
    assert _unexpressed(set(SIDECAR_MATRIX) | {"new_solver_report.json"}) == [
        "new_solver_report.json"]
