"""An extension seam, so a user can add what nobody has to maintain.

The problem this project actually has is that it outgrew one maintainer. An
extension point helps with that in a way no feature does: it lets somebody add
a resource family, a diagnostic or a dossier section without any of it landing
in this repository.

Where extensions may live, and why it matters
---------------------------------------------

**Only in `<data root>/extensions/`, and only when explicitly enabled.**

That is not caution for its own sake. `import_project_backup` unpacks a shared
`.atlas` archive into a *world* directory. If extensions loaded from world
folders, then importing a world somebody sent you would run their code — a
world file would be an executable. The separation is structural: worlds are
data, extensions are code, and they live in different places.

Enabling extensions means agreeing to run Python that you put there yourself.
That is the same trust you already extend to CartoVox, and no more — but it is a
real decision, so it is off until made.

What an extension gets, and what it cannot do
---------------------------------------------

A hook receives a read-only context: the finished world's directory, its
config and its saved fields. It returns data — lines, records, layers,
findings. It does not mutate the simulation, because a world that cannot be
reproduced from its seed and config is not a world CartoVox can stand behind.

One misbehaving extension must never take a run with it. Every hook is called
inside its own guard and a failure is reported, named, and stepped over — the
same rule the annotation layers learned the hard way.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import traceback
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

SCHEMA_VERSION = 1

#: Bumped when a hook's signature or contract changes. An extension declares
#: the version it was written against and is refused if it cannot be honoured.
API_VERSION = 1

EXTENSIONS_DIRNAME = "extensions"
MANIFEST_NAME = "atlas_extension.json"

#: The hooks an extension may implement. Deliberately few: every one of these
#: reads a finished world and returns data.
HOOKS = (
    # describe_world(context) -> list[str]        lines for the dossier
    "describe_world",
    # derive_layers(context) -> dict[str, array]  extra rasters, saved beside
    "derive_layers",
    # health_checks(context) -> list[dict]        diagnostics
    "health_checks",
    # search_records(context) -> list[dict]       entries for library search
    "search_records",
)

#: Largest extension source accepted, so a stray archive is not imported.
MAX_SOURCE_BYTES = 2 * 1024 * 1024


class ExtensionContext:
    """What a hook is given: a finished world, read-only.

    Deliberately a plain object with no setters and no reference back to the
    simulation. An extension observes and reports; it does not steer.
    """

    __slots__ = ("world_dir", "world_id", "config", "fields", "summary")

    def __init__(self, world_dir: str, world_id: str = "", config=None,
                 fields: Mapping[str, Any] = None,
                 summary: Mapping[str, Any] = None):
        self.world_dir = str(world_dir)
        self.world_id = str(world_id or os.path.basename(str(world_dir)))
        self.config = config
        self.fields = dict(fields or {})
        self.summary = dict(summary or {})

    def field(self, name: str, default=None):
        """One saved simulation field, or `default` when the world lacks it."""
        return self.fields.get(name, default)


def extensions_root(data_root: str) -> str:
    return os.path.join(str(data_root), EXTENSIONS_DIRNAME)


def _is_inside_worlds(path: str, worlds_root: str) -> bool:
    """True when a path lies under the worlds library.

    The one check this module exists to make. A shared world archive must
    never be able to contribute code.
    """
    try:
        candidate = os.path.realpath(path)
        library = os.path.realpath(worlds_root)
    except OSError:
        return True
    return candidate == library or candidate.startswith(library + os.sep)


def _read_manifest(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_module(name: str, source_path: str):
    spec = importlib.util.spec_from_file_location(name, source_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {source_path}")
    module = importlib.util.module_from_spec(spec)
    # Registered before execution so a module that imports itself resolves.
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def discover(data_root: str, worlds_root: str = "",
             enabled: bool = False) -> Dict[str, Any]:
    """Find and load extensions, reporting everything that did not load.

    Returns a report rather than raising. A broken extension is the user's
    problem to fix and must never be CartoVox's problem to crash over.
    """
    report: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "api_version": API_VERSION,
        "enabled": bool(enabled),
        "root": extensions_root(data_root),
        "loaded": [],
        "skipped": [],
        "modules": {},
    }
    if not enabled:
        report["note"] = (
            "Extensions are off. Turn them on only for code you put in "
            f"{report['root']} yourself; a world you were sent is data, "
            "never code.")
        return report

    root = report["root"]
    worlds_root = worlds_root or os.path.join(str(data_root), "worlds")
    if _is_inside_worlds(root, worlds_root):
        report["skipped"].append({
            "name": EXTENSIONS_DIRNAME,
            "reason": "The extensions directory may not live inside the "
                      "worlds library: an imported world would become code."})
        return report
    if not os.path.isdir(root):
        report["note"] = f"No extensions directory at {root}."
        return report

    for entry in sorted(os.listdir(root)):
        if entry.startswith(".") or entry.startswith("_"):
            continue
        path = os.path.join(root, entry)
        name = entry[:-3] if entry.endswith(".py") else entry
        manifest: Dict[str, Any] = {}
        if os.path.isdir(path):
            manifest = _read_manifest(os.path.join(path, MANIFEST_NAME))
            source = os.path.join(path, manifest.get("entry") or "__init__.py")
        elif entry.endswith(".py"):
            source = path
        else:
            continue

        def skip(reason):
            report["skipped"].append({"name": name, "reason": reason})

        if not os.path.isfile(source):
            skip("no module to load")
            continue
        if os.path.islink(source):
            skip("symlinked sources are not loaded")
            continue
        try:
            if os.path.getsize(source) > MAX_SOURCE_BYTES:
                skip("source is larger than an extension should be")
                continue
        except OSError as exc:
            skip(f"unreadable: {exc}")
            continue

        declared = manifest.get("api_version", API_VERSION)
        try:
            declared = int(declared)
        except (TypeError, ValueError):
            declared = -1
        if declared != API_VERSION:
            skip(f"written for extension API v{declared}; this CartoVox "
                 f"speaks v{API_VERSION}")
            continue

        try:
            module = _load_module(f"atlas_ext_{name}", source)
        except BaseException as exc:      # user code: anything may come out
            skip(f"{type(exc).__name__}: {exc}")
            continue

        provided = [hook for hook in HOOKS if callable(getattr(module, hook,
                                                               None))]
        if not provided:
            skip("implements none of the extension hooks")
            continue
        report["modules"][name] = module
        report["loaded"].append({
            "name": name,
            "version": str(manifest.get("version") or
                           getattr(module, "__version__", "")),
            "description": str(manifest.get("description") or
                               (module.__doc__ or "").strip().split("\n")[0]),
            "hooks": provided,
        })
    return report


def run_hook(report: Mapping[str, Any], hook: str,
             context: ExtensionContext) -> Dict[str, Any]:
    """Call one hook on every extension that provides it.

    Each call is guarded on its own. One extension raising must not lose the
    results of the others, and must not fail the world.
    """
    if hook not in HOOKS:
        raise ValueError(f"Unknown extension hook {hook!r}")
    results: List[Any] = []
    failures: List[Dict[str, str]] = []
    for name, module in (report.get("modules") or {}).items():
        function = getattr(module, hook, None)
        if not callable(function):
            continue
        try:
            value = function(context)
        except BaseException as exc:      # user code: anything may come out
            failures.append({
                "extension": name, "hook": hook,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(limit=4),
            })
            continue
        if value is None:
            continue
        results.append({"extension": name, "value": value})
    return {"hook": hook, "results": results, "failures": failures}


def collect_lines(report: Mapping[str, Any],
                  context: ExtensionContext) -> Dict[str, Any]:
    """Dossier lines contributed by extensions, attributed to their source."""
    outcome = run_hook(report, "describe_world", context)
    lines = []
    for entry in outcome["results"]:
        value = entry["value"]
        if isinstance(value, str):
            value = [value]
        for line in list(value)[:40]:
            text = str(line).strip()[:400]
            if text:
                lines.append({"extension": entry["extension"], "line": text})
    return {"lines": lines, "failures": outcome["failures"]}


def collect_records(report: Mapping[str, Any],
                    context: ExtensionContext) -> Dict[str, Any]:
    """Search records contributed by extensions."""
    outcome = run_hook(report, "search_records", context)
    records = []
    for entry in outcome["results"]:
        for row in list(entry["value"] or [])[:500]:
            if not isinstance(row, Mapping):
                continue
            title = str(row.get("title") or "").strip()[:200]
            if not title:
                continue
            records.append({
                "kind": "note",
                "title": title,
                "body": str(row.get("body") or "").strip()[:600],
                "reference": f"extension:{entry['extension']}",
            })
    return {"records": records, "failures": outcome["failures"]}


def collect_findings(report: Mapping[str, Any],
                     context: ExtensionContext) -> Dict[str, Any]:
    """Diagnostics contributed by extensions, for simulation health."""
    outcome = run_hook(report, "health_checks", context)
    findings = []
    for entry in outcome["results"]:
        for row in list(entry["value"] or [])[:60]:
            if not isinstance(row, Mapping):
                continue
            findings.append({
                "extension": entry["extension"],
                "id": str(row.get("id") or "")[:80],
                "status": (str(row.get("status") or "note")[:20]
                           if str(row.get("status") or "note") in
                           ("pass", "note", "warning", "error") else "note"),
                "summary": str(row.get("summary") or "")[:400],
            })
    return {"findings": findings, "failures": outcome["failures"]}


def summarise(report: Mapping[str, Any]) -> Dict[str, Any]:
    """The JSON-safe part of a discovery report."""
    return {key: value for key, value in report.items() if key != "modules"}


EXAMPLE_EXTENSION = '''\
"""An example CartoVox extension.

Drop this in <data root>/extensions/ as `example.py` and set
`extensions_enabled` to see it run. It receives a finished world and returns
data; it cannot change the simulation.
"""

__version__ = "1.0"


def describe_world(context):
    """Lines added to the world's dossier."""
    elevation = context.field("elevation")
    if elevation is None:
        return ["This extension found no elevation grid to measure."]
    return [f"The highest ground reaches {float(elevation.max()):.0f} m."]


def health_checks(context):
    """Diagnostics added to the simulation-health report."""
    land = context.field("land")
    if land is None:
        return []
    share = float(land.mean())
    return [{
        "id": "example.land_share",
        "status": "pass" if 0.1 < share < 0.9 else "warning",
        "summary": f"Land covers {share:.0%} of the planet.",
    }]


def search_records(context):
    """Entries this extension contributes to library search."""
    return [{"title": f"Example note for {context.world_id}",
             "body": "Written by the example extension."}]
'''
