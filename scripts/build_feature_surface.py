#!/usr/bin/env python3
"""Build Atlas Studio's additive feature-preservation manifest.

The manifest is deliberately extracted from the product's existing sources of
truth.  It is not another feature registry.  Its baseline records the public
surface at v0.7.6 so later work can add or improve capabilities while a test
guards against making an established control, route, map, setting, workflow,
storage key, bridge method, or CLI flag silently disappear.

Run without arguments to print the current surface.  Refreshing the historical
baseline is intentionally explicit and should only follow a semantic review::

    python3 scripts/build_feature_surface.py --write-baseline
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
from dataclasses import fields
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = (
    ROOT / "tests" / "fixtures" / "professionalization"
    / "feature-surface-v076.json"
)
SURFACE_SCHEMA_VERSION = 1

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


CONTROL_TAGS = {"a", "button", "input", "select", "summary", "textarea"}
VOID_TAGS = {"input"}
STORAGE_PREFIXES = ("atlasStudio.", "fantasymap.", "atlas.")
CLI_GLOBS = ("*.py", "world/*.py", "desktop/*.py")


def _normalise_text(value: str | None) -> str:
    return " ".join(str(value or "").split())


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    return str(value)


class _ControlParser(HTMLParser):
    """Collect source-defined controls without requiring a browser runtime."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.controls: list[dict[str, Any]] = []
        self._open: list[tuple[str, dict[str, Any]]] = []

    def handle_starttag(self, tag: str,
                        attrs: list[tuple[str, str | None]]) -> None:
        if tag not in CONTROL_TAGS:
            return
        values = {name: value for name, value in attrs}
        record: dict[str, Any] = {
            "tag": tag,
            "id": values.get("id"),
            "name": values.get("name"),
            "type": values.get("type"),
            "class": _normalise_text(values.get("class")),
            "aria_label": _normalise_text(values.get("aria-label")),
            "title": _normalise_text(values.get("title")),
            "data": {
                name: value if value is not None else ""
                for name, value in sorted(values.items())
                if name.startswith("data-")
            },
            "_text": [],
        }
        self.controls.append(record)
        if tag not in VOID_TAGS:
            self._open.append((tag, record))

    def handle_data(self, data: str) -> None:
        for _tag, record in self._open:
            record["_text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index][0] == tag:
                del self._open[index:]
                return


def _control_base(record: dict[str, Any]) -> str:
    if record["id"]:
        return f"id:{record['id']}"
    if record["name"]:
        return f"name:{record['tag']}:{record['name']}"
    data = record["data"]
    if data:
        encoded = ";".join(f"{key}={data[key]}" for key in sorted(data))
        return f"data:{record['tag']}:{encoded}"
    label = (record["aria_label"] or record["text"] or record["title"]
             or record["type"] or "unnamed")
    return f"label:{record['tag']}:{label}"


def _html_surface() -> dict[str, Any]:
    source = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    parser = _ControlParser()
    parser.feed(source)
    for record in parser.controls:
        record["text"] = _normalise_text("".join(record.pop("_text")))
        record["accessible_name"] = (
            record["aria_label"] or record["text"] or record["title"]
        )

    bases = [_control_base(record) for record in parser.controls]
    totals = Counter(bases)
    seen: Counter[str] = Counter()
    controls = []
    for record, base in zip(parser.controls, bases):
        seen[base] += 1
        identity = (base if totals[base] == 1
                    else f"{base}|occurrence:{seen[base]}")
        record["identity"] = identity
        controls.append(record)
    controls.sort(key=lambda row: row["identity"])

    tab_pattern = re.compile(
        r'<section\s+id="tab-([a-z0-9-]+)"\s+class="[^"]*\btab-view\b')
    html_tabs = sorted(set(tab_pattern.findall(source)))
    primary = sorted({
        row["data"]["data-workspace"]
        for row in controls
        if "workspace-btn" in row["class"].split()
        and row["data"].get("data-workspace")
    })
    contextual = sorted({
        f"{row['data']['data-workspace']}:{row['data']['data-tab']}"
        for row in controls
        if row["data"].get("data-workspace")
        and row["data"].get("data-tab")
    })
    return {
        "controls": controls,
        "html_tabs": html_tabs,
        "primary_workspaces": primary,
        "contextual_tabs": contextual,
    }


def _literal_strings(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return set().union(*(_literal_strings(item) for item in node.elts))
    return set()


def _path_constraints(node: ast.AST) -> dict[str, set[str]]:
    out = {"exact": set(), "starts": set(), "ends": set(), "contains": set()}
    for part in ast.walk(node):
        if isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
            if (isinstance(part.func.value, ast.Name)
                    and part.func.value.id == "path"
                    and part.func.attr in {"startswith", "endswith"}
                    and part.args):
                key = "starts" if part.func.attr == "startswith" else "ends"
                out[key].update(_literal_strings(part.args[0]))
        elif isinstance(part, ast.Compare) and len(part.ops) == 1:
            left = part.left
            right = part.comparators[0]
            op = part.ops[0]
            if isinstance(left, ast.Name) and left.id == "path":
                if isinstance(op, ast.Eq):
                    out["exact"].update(_literal_strings(right))
                elif isinstance(op, ast.In):
                    out["exact"].update(_literal_strings(right))
            elif (isinstance(right, ast.Name) and right.id == "path"
                  and isinstance(op, ast.In)):
                out["contains"].update(_literal_strings(left))
    return out


def _merge_constraints(*rows: dict[str, set[str]]) -> dict[str, set[str]]:
    return {
        key: set().union(*(row.get(key, set()) for row in rows))
        for key in ("exact", "starts", "ends", "contains")
    }


def _route_base(prefix: str) -> str:
    known = {
        "/api/worlds/": "/api/worlds/{world_id}",
        "/api/geologic-history/": "/api/geologic-history/{history_id}",
        "/api/trash/": "/api/trash/{entry_id}",
    }
    return known.get(prefix, prefix.rstrip("/") + "/{path}")


def _route_patterns(constraints: dict[str, set[str]]) -> set[str]:
    patterns = {
        path for path in constraints["exact"] if path.startswith("/api/")
    }
    for prefix in constraints["starts"]:
        if not prefix.startswith("/api/"):
            continue
        base = _route_base(prefix)
        suffixes = {
            suffix for suffix in constraints["ends"] if suffix.startswith("/")
        }
        fragments = {
            value for value in constraints["contains"]
            if value.startswith("/")
        }
        if suffixes:
            for suffix in suffixes:
                missing_fragments = {
                    fragment for fragment in fragments
                    if fragment.rstrip("/") not in suffix
                }
                if missing_fragments:
                    patterns.update(
                        base + fragment.rstrip("/") + "/{path}" + suffix
                        for fragment in missing_fragments
                    )
                else:
                    patterns.add(base + suffix)
            continue
        if fragments:
            patterns.update(base + fragment.rstrip("/") + "/{path}"
                            for fragment in fragments)
        else:
            patterns.add(base)
    return patterns


def _api_routes() -> list[dict[str, str]]:
    tree = ast.parse((ROOT / "studio.py").read_text(encoding="utf-8"),
                     filename="studio.py")
    methods = {
        "_dispatch_get": "GET",
        "_dispatch_post": "POST",
        "_dispatch_patch": "PATCH",
        "_dispatch_delete": "DELETE",
    }
    found: set[tuple[str, str]] = set()

    def walk_statements(statements: Iterable[ast.stmt], method: str,
                        inherited: dict[str, set[str]]) -> None:
        for statement in statements:
            if not isinstance(statement, ast.If):
                continue
            own = _path_constraints(statement.test)
            combined = _merge_constraints(inherited, own)
            # An inner ``if path.endswith('/image')`` often selects behavior
            # inside a route already identified by its parent's complete
            # suffix.  Do not invent a new top-level ``/image`` endpoint from
            # that refinement.  Inner suffixes do combine with a parent that
            # supplied only a prefix/family marker.
            effective = combined
            if (not own["exact"] and not own["starts"]
                    and (inherited["exact"] or inherited["ends"])):
                effective = {
                    "exact": set(), "starts": set(), "ends": set(),
                    "contains": set(),
                }
            for pattern in _route_patterns(effective):
                found.add((method, pattern))
            walk_statements(statement.body, method, combined)
            # ``elif`` is represented as the sole statement in ``orelse`` and
            # is a sibling condition, not a child of the preceding branch.
            if len(statement.orelse) == 1 and isinstance(statement.orelse[0], ast.If):
                walk_statements(statement.orelse, method, inherited)
            else:
                walk_statements(statement.orelse, method, combined)

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in methods:
            walk_statements(node.body, methods[node.name], {
                "exact": set(), "starts": set(), "ends": set(),
                "contains": set(),
            })
    return [
        {"identity": f"{method} {pattern}", "method": method,
         "pattern": pattern}
        for method, pattern in sorted(found)
    ]


def _workflow_surface() -> dict[str, Any]:
    from world import workflows

    def action_ids(row: dict[str, Any]) -> list[str]:
        return sorted({
            str(action.get("element") or action.get("label"))
            for action in row.get("actions", ())
            if action.get("element") or action.get("label")
        })

    return {
        "schema_version": workflows.SCHEMA_VERSION,
        "tabs": sorted(workflows.TABS),
        "paths": sorted(({
            "id": row["id"], "name": row["name"], "tab": row["tab"],
            "first_action": row["first_action"].get("element")
                            or row["first_action"].get("label"),
        } for row in workflows.PATHS), key=lambda row: row["id"]),
        "purposes": sorted(({
            "id": row["id"], "name": row["name"],
            "tools": sorted(row.get("tools", ())),
            "atlas_default": bool(row.get("atlas")),
            "config_fields": sorted(row.get("config", {})),
            "actions": action_ids(row),
            "map_policy": "complete_catalog",
        } for row in workflows.PURPOSES), key=lambda row: row["id"]),
        "capability_tour": sorted(({
            "id": row["id"], "label": row["label"], "tab": row["tab"],
            "element": row.get("element"),
            "requires_world": bool(row.get("requires_world")),
        } for row in workflows.CAPABILITY_TOUR), key=lambda row: row["id"]),
        "map_view_routes": [
            {"id": key, "route": value}
            for key, value in sorted(workflows.MAP_VIEW_ROUTES.items())
        ],
        "runtime_map_families": [
            {"id": key, "route": value}
            for key, value in sorted(workflows.RUNTIME_MAP_VIEW_ROUTES.items())
        ],
    }


def _config_surface() -> dict[str, Any]:
    from world.config import (CONFIG_SCHEMA_VERSION, LIMITS, SETTING_CHOICES,
                              PlanetConfig, _HIDDEN_IN_STUDIO, config_schema)

    cfg = PlanetConfig()
    exposed_groups = config_schema(cfg)
    group_by_field = {
        row["name"]: group["id"]
        for group in exposed_groups for row in group["fields"]
    }
    records = []
    for field in fields(cfg):
        value = getattr(cfg, field.name)
        bounds = LIMITS.get(field.name)
        records.append({
            "name": field.name,
            "type": type(value).__name__,
            "default": _json_value(value),
            "exposed": field.name in group_by_field,
            "group": group_by_field.get(field.name),
            "hidden_compatibility": field.name in _HIDDEN_IN_STUDIO,
            "min": bounds[0] if bounds else None,
            "max": bounds[1] if bounds else None,
            "choices": [choice for choice, _label
                        in SETTING_CHOICES.get(field.name, ())],
        })
    return {
        "schema_version": CONFIG_SCHEMA_VERSION,
        "groups": [
            {"id": group["id"], "name": group["name"],
             "field_count": len(group["fields"])}
            for group in exposed_groups
        ],
        "fields": sorted(records, key=lambda row: row["name"]),
    }


def _map_surface() -> dict[str, Any]:
    from world.map_catalog import (MAP_CATALOG_SCHEMA_VERSION, MAP_GROUPS,
                                   STATIC_MAP_VIEWS, STYLE_TITLES)
    from world.plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME
    from world.workflows import RUNTIME_MAP_VIEW_ROUTES

    return {
        "schema_version": MAP_CATALOG_SCHEMA_VERSION,
        "groups": sorted(({
            "id": row["id"], "title": row["title"],
        } for row in MAP_GROUPS), key=lambda row: row["id"]),
        "static_views": sorted(({
            "id": row["id"], "group": row["group"], "title": row["title"],
            "inspectable": bool(row.get("inspectable")),
            "source": _json_value(row.get("filename") or row.get("filenames")),
        } for row in STATIC_MAP_VIEWS), key=lambda row: row["id"]),
        "styles": [
            {"id": key, "title": value}
            for key, value in sorted(STYLE_TITLES.items())
        ],
        "runtime_families": sorted(RUNTIME_MAP_VIEW_ROUTES),
        "canonical_atlas_files": sorted({
            WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME,
        }),
    }


def _storage_keys() -> list[str]:
    paths = sorted((ROOT / "web").glob("*.js")) + [ROOT / "web" / "index.html"]
    literal_call = re.compile(
        r"(?:localStorage|sessionStorage)\."
        r"(?:getItem|setItem|removeItem)\(\s*(['\"`])"
        r"((?:atlasStudio|fantasymap|atlas)\.[^'\"`]+?)\1")
    assigned_key = re.compile(
        r"\b(?:const|let|var)\s+[A-Z][A-Z0-9_]*\s*=\s*(['\"`])"
        r"((?:atlasStudio|fantasymap|atlas)\.[^'\"`]+?)\1")
    template_key = re.compile(
        r"`((?:atlasStudio|fantasymap|atlas)\.[^`]*?\$\{[^`]+)`")
    keys = set()
    for path in paths:
        source = path.read_text(encoding="utf-8")
        for pattern in (literal_call, assigned_key):
            for match in pattern.finditer(source):
                value = match.group(2)
                if value.startswith(STORAGE_PREFIXES):
                    keys.add(value)
        for match in template_key.finditer(source):
            value = re.sub(r"\$\{[^}]+}", "*", match.group(1))
            keys.add(value)
    return sorted(keys)


def _desktop_bridge_methods() -> list[str]:
    tree = ast.parse((ROOT / "desktop" / "api.py").read_text(encoding="utf-8"),
                     filename="desktop/api.py")
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "DesktopApi":
            return sorted(
                child.name for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                and not child.name.startswith("_")
            )
    raise RuntimeError("desktop/api.py does not define DesktopApi")


def _cli_flags() -> list[dict[str, str]]:
    paths = sorted(set().union(*(ROOT.glob(pattern) for pattern in CLI_GLOBS)))
    rows = set()
    for path in paths:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"),
                             filename=str(path.relative_to(ROOT)))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if (not isinstance(node, ast.Call)
                    or not isinstance(node.func, ast.Attribute)
                    or node.func.attr != "add_argument"):
                continue
            for arg in node.args:
                if (isinstance(arg, ast.Constant)
                        and isinstance(arg.value, str)
                        and arg.value.startswith("-")):
                    relative = str(path.relative_to(ROOT))
                    rows.add((relative, arg.value))
    return [
        {"identity": f"{path}:{flag}", "file": path, "flag": flag}
        for path, flag in sorted(rows)
    ]


def _schema_constants() -> list[dict[str, Any]]:
    rows = []
    for path in sorted((ROOT / "world").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            name = None
            value_node = None
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                if isinstance(node.targets[0], ast.Name):
                    name = node.targets[0].id
                    value_node = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                name = node.target.id
                value_node = node.value
            if (not name or "SCHEMA_VERSION" not in name
                    or not isinstance(value_node, ast.Constant)
                    or not isinstance(value_node.value, (int, str))):
                continue
            module = f"world.{path.stem}"
            rows.append({
                "identity": f"{module}:{name}",
                "module": module,
                "constant": name,
                "value": value_node.value,
            })
    return sorted(rows, key=lambda row: row["identity"])


def _persistence_surface(api_routes: list[dict[str, str]]) -> dict[str, Any]:
    from world.manifest import AUTHORITATIVE_FILES, MANIFEST_NAME, SCHEMA_VERSION
    from world.plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME
    from world.project_backup import BACKUP_FILENAME
    from world.scientific_export import _METADATA_FILES

    export_routes = sorted(
        row["identity"] for row in api_routes
        if ("/export/" in row["pattern"]
            or row["pattern"].endswith("/handbooks/zip")
            or row["pattern"].endswith("/codex/zip"))
    )
    return {
        "world_manifest": MANIFEST_NAME,
        "world_manifest_schema": SCHEMA_VERSION,
        "authoritative_files": sorted(AUTHORITATIVE_FILES),
        "scientific_metadata_files": sorted(_METADATA_FILES),
        "canonical_files": sorted({
            MANIFEST_NAME, BACKUP_FILENAME, WORLD_PLATE_FILENAME,
            WORLD_UNLABELLED_FILENAME,
        }),
        "export_routes": export_routes,
        "schema_constants": _schema_constants(),
    }


def _summary(manifest: dict[str, Any]) -> dict[str, int]:
    return {
        "api_routes": len(manifest["api_routes"]),
        "cli_flags": len(manifest["cli_flags"]),
        "config_fields": len(manifest["config"]["fields"]),
        "contextual_tabs": len(manifest["html"]["contextual_tabs"]),
        "controls": len(manifest["html"]["controls"]),
        "desktop_bridge_methods": len(manifest["desktop_bridge_methods"]),
        "map_static_views": len(manifest["maps"]["static_views"]),
        "storage_keys": len(manifest["storage_keys"]),
        "workflow_paths": len(manifest["workflows"]["paths"]),
        "workflow_purposes": len(manifest["workflows"]["purposes"]),
    }


def build_feature_surface() -> dict[str, Any]:
    html = _html_surface()
    routes = _api_routes()
    manifest = {
        "schema_version": SURFACE_SCHEMA_VERSION,
        "contract": "atlas-feature-surface",
        "baseline_release": "v0.7.6",
        "html": html,
        "workflows": _workflow_surface(),
        "config": _config_surface(),
        "maps": _map_surface(),
        "api_routes": routes,
        "storage_keys": _storage_keys(),
        "desktop_bridge_methods": _desktop_bridge_methods(),
        "cli_flags": _cli_flags(),
        "persistence": _persistence_surface(routes),
    }
    manifest["summary"] = _summary(manifest)
    return manifest


def _current_commit() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
            stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def write_baseline(path: Path = BASELINE_PATH) -> dict[str, Any]:
    manifest = build_feature_surface()
    manifest["baseline_commit"] = _current_commit()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False)
                    + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-baseline", action="store_true",
        help="replace the reviewed historical baseline fixture",
    )
    args = parser.parse_args(argv)
    if args.write_baseline:
        manifest = write_baseline()
        print(f"Wrote {BASELINE_PATH.relative_to(ROOT)}")
        print(json.dumps(manifest["summary"], indent=2))
        return 0
    print(json.dumps(build_feature_surface(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
