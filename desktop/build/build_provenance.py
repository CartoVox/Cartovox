"""Deterministic build record and CycloneDX SBOM for frozen CartoVox releases."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
import platform
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
import uuid

from packaging.markers import default_environment
from packaging.requirements import Requirement


ROOT = Path(__file__).resolve().parents[2]
BUILD_PROVENANCE_SCHEMA_VERSION = 1
SBOM_FILENAME = "sbom.cdx.json"
BUILD_RECORD_FILENAME = "build-record.json"

# Direct release inputs are deliberate. Test-only packages do not belong in a
# frozen-app SBOM merely because they share the builder environment.
DEPENDENCIES = (
    ("numpy", "runtime"),
    ("Pillow", "runtime"),
    ("matplotlib", "runtime"),
    ("opencv-python-headless", "runtime"),
    ("pypdf", "runtime"),
    ("pywebview", "runtime"),
    ("cryptography", "runtime"),
    ("PySide6", "runtime-linux"),
    ("pyinstaller", "build"),
)


def _command(*parts: str) -> str | None:
    try:
        result = subprocess.run(
            list(parts), cwd=ROOT, capture_output=True, text=True,
            check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    value = (result.stdout or "").strip()
    return value if result.returncode == 0 and value else None


def _source_commit() -> str:
    override = os.environ.get("ATLAS_BUILD_SOURCE_COMMIT", "").strip()
    return override or _command("git", "rev-parse", "HEAD") or "unknown"


def _source_tree(commit: str) -> str:
    override = os.environ.get("ATLAS_BUILD_SOURCE_TREE", "").strip()
    return override or _command("git", "rev-parse", f"{commit}^{{tree}}") or "unknown"


def _source_dirty() -> bool | None:
    override = os.environ.get("ATLAS_BUILD_SOURCE_DIRTY", "").strip().lower()
    if override in {"true", "false"}:
        return override == "true"
    result = _command("git", "status", "--porcelain", "--untracked-files=all")
    if result is None:
        # `_command` cannot distinguish an empty successful stdout. Ask git for
        # repository identity so clean and unavailable remain distinct.
        return False if _command("git", "rev-parse", "--git-dir") else None
    return bool(result)


def _build_timestamp(commit: str) -> tuple[int, str]:
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if not raw and commit != "unknown":
        raw = _command("git", "show", "-s", "--format=%ct", commit) or ""
    try:
        epoch = int(raw)
    except ValueError:
        epoch = int(datetime.now(timezone.utc).timestamp())
    rendered = datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace(
        "+00:00", "Z")
    return epoch, rendered


def _normalized_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def distribution_fingerprint(distribution: Any) -> tuple[str, int]:
    """Hash installed wheel-record identities without rereading huge bundles."""
    digest = hashlib.sha256()
    count = 0
    for entry in sorted(distribution.files or (), key=lambda row: str(row)):
        relative = str(entry).replace(os.sep, "/")
        recorded = str(entry.hash or "")
        size = str(entry.size or "")
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(recorded.encode("ascii", errors="replace"))
        digest.update(b"\0")
        digest.update(size.encode("ascii", errors="replace"))
        digest.update(b"\n")
        count += 1
    return digest.hexdigest(), count


def _active_requirements(distribution, system: str) -> list[str]:
    environment = default_environment()
    environment["sys_platform"] = {
        "linux": "linux", "darwin": "darwin", "windows": "win32",
    }.get(system, environment["sys_platform"])
    environment["extra"] = ""
    names = []
    for raw in distribution.requires or ():
        requirement = Requirement(raw)
        if requirement.marker and not requirement.marker.evaluate(environment):
            continue
        names.append(_normalized_name(requirement.name))
    return sorted(set(names))


def _licence(distribution: Any) -> dict | None:
    """The licence a distribution declares, as CycloneDX wants it.

    An SPDX ``License-Expression`` (PEP 639) is used as written. Otherwise the
    Trove licence classifiers are named, and failing those a short one-line
    ``License`` field; a long ``License`` field is usually the whole licence
    text, which is not a name. Nothing is guessed: no declaration, no entry.
    """
    meta = distribution.metadata
    expression = (meta.get("License-Expression") or "").strip()
    if expression:
        return {"expression": expression}
    classifiers = (meta.get_all("Classifier") if hasattr(meta, "get_all")
                   else meta.get("Classifier")) or []
    if isinstance(classifiers, str):
        classifiers = [classifiers]
    names = [value.split("::")[-1].strip() for value in classifiers
             if value.startswith("License ::") and value.split("::")[-1].strip()
             not in ("OSI Approved", "")]
    if names:
        return {"names": sorted(dict.fromkeys(names))}
    declared = (meta.get("License") or "").strip()
    if declared and "\n" not in declared and len(declared) <= 80 and declared.upper() != "UNKNOWN":
        return {"names": [declared]}
    return None


def dependency_inventory(*, system: str | None = None,
                         require_installed: bool = False) -> list[dict]:
    """Return the resolved release dependency closure and fingerprints."""
    system = (system or platform.system()).lower()
    roots = []
    for requested_name, scope in DEPENDENCIES:
        if scope == "runtime-linux" and system != "linux":
            continue
        roots.append((requested_name, (
            "runtime" if scope.startswith("runtime") else scope)))

    pending = [(name, scope, True, "cartovox")
               for name, scope in roots]
    states: dict[str, dict] = {}
    distributions = {}
    missing = set()
    while pending:
        requested_name, scope, direct, parent = pending.pop(0)
        normalized = _normalized_name(requested_name)
        try:
            distribution = metadata.distribution(requested_name)
        except metadata.PackageNotFoundError:
            missing.add(requested_name)
            continue
        distributions[normalized] = distribution
        state = states.setdefault(normalized, {
            "scope": scope,
            "direct": False,
            "required_by": set(),
            "expanded_scopes": set(),
        })
        state["direct"] = state["direct"] or direct
        state["required_by"].add(parent)
        if scope == "runtime":
            state["scope"] = "runtime"
        if scope in state["expanded_scopes"]:
            continue
        state["expanded_scopes"].add(scope)
        for dependency in _active_requirements(distribution, system):
            pending.append((dependency, scope, False, normalized))

    if require_installed and missing:
        raise RuntimeError(
            "Release build environment is missing: " + ", ".join(sorted(missing)))

    records = []
    for normalized, state in states.items():
        distribution = distributions[normalized]
        name = distribution.metadata.get("Name") or normalized
        fingerprint, file_count = distribution_fingerprint(distribution)
        records.append({
            "name": name,
            "normalized_name": _normalized_name(name),
            "version": distribution.version,
            "scope": state["scope"],
            "direct": state["direct"],
            "required_by": sorted(state["required_by"]),
            "requires": _active_requirements(distribution, system),
            "license": _licence(distribution),
            "content_fingerprint": {
                "algorithm": "SHA-256",
                "value": fingerprint,
                "basis": "sorted installed wheel RECORD identities",
                "file_count": file_count,
            },
        })
    return sorted(records, key=lambda row: row["normalized_name"])


def _node_version() -> str | None:
    return _command("node", "--version")


def _artifact_names(version: str, system: str, machine: str) -> list[str]:
    from desktop.version import installer_stem

    system_key = system.lower()
    machine_key = machine.lower()
    if system_key == "darwin":
        architecture = "arm64" if machine_key in {"arm64", "aarch64"} else "x64"
        return [f"{installer_stem(version)}-macOS-{architecture}.dmg"]
    if system_key == "windows":
        return [f"{installer_stem(version)}-Windows-Setup.exe"]
    if system_key == "linux":
        from desktop.build.release_checksums import linux_appimage_name
        from desktop.version import version_tuple
        names = [
            f"{installer_stem(version)}-Linux-x64.deb",
            f"{installer_stem(version)}-Linux-x64-glibc2.34-portable.tar.gz",
        ]
        if version_tuple(version) >= (1, 1, 1):
            names.append(linux_appimage_name(version))
        return names
    return []


def _json_bytes(payload: dict) -> bytes:
    """Use the same UTF-8/LF payload for hashing and disk writes on every OS."""
    return (json.dumps(
        payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def build_documents(*, system: str | None = None,
                    machine: str | None = None,
                    require_installed: bool = False,
                    transport_kernel: dict | None = None) -> tuple[dict, dict]:
    """Build JSON-safe SBOM and record documents from one source checkout.

    ``transport_kernel`` is what desktop/build/build.py's
    ``transport_kernel_record`` says this build bundles; a record written
    without it says the build carries none.
    """
    from desktop.version import APP_DISPLAY_NAME, APP_VERSION
    system = system or platform.system()
    machine = machine or platform.machine()
    commit = _source_commit()
    tree = _source_tree(commit)
    epoch, timestamp = _build_timestamp(commit)
    dependencies = dependency_inventory(
        system=system, require_installed=require_installed)
    root_ref = f"pkg:generic/cartovox@{APP_VERSION}"
    dependency_by_name = {
        row["normalized_name"]: row for row in dependencies
    }
    component_refs = [
        f"pkg:pypi/{row['normalized_name']}@{row['version']}"
        for row in dependencies
        if row["scope"] == "runtime" and row["direct"]
    ]
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": "urn:uuid:" + str(uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"atlas:{APP_VERSION}:{commit}:{system.lower()}:{machine.lower()}")),
        "version": 1,
        "metadata": {
            "timestamp": timestamp,
            "component": {
                "type": "application", "bom-ref": root_ref,
                "name": APP_DISPLAY_NAME, "version": APP_VERSION,
            },
            "properties": [
                {"name": "atlas:source-commit", "value": commit},
                {"name": "atlas:platform", "value": system},
                {"name": "atlas:architecture", "value": machine},
                {"name": "atlas:python", "value": platform.python_version()},
                {"name": "atlas:node", "value": _node_version() or "unavailable"},
            ],
        },
        "components": [
            {
                "type": "library" if row["scope"] == "runtime" else "application",
                "bom-ref": f"pkg:pypi/{row['normalized_name']}@{row['version']}",
                "name": row["name"], "version": row["version"],
                "scope": "required" if row["scope"] == "runtime" else "excluded",
                "purl": f"pkg:pypi/{row['normalized_name']}@{row['version']}",
                **({"licenses": ([{"expression": row["license"]["expression"]}]
                                 if "expression" in row["license"] else
                                 [{"license": {"name": name}} for name in row["license"]["names"]])}
                   if row.get("license") else {}),
                "properties": [
                    {
                        "name": "atlas:installed-record-fingerprint-sha256",
                        "value": row["content_fingerprint"]["value"],
                    },
                    {
                        "name": "atlas:fingerprint-basis",
                        "value": row["content_fingerprint"]["basis"],
                    },
                    {
                        "name": "atlas:direct-release-input",
                        "value": str(row["direct"]).lower(),
                    },
                ],
            }
            for row in dependencies
        ],
        "dependencies": [
            {"ref": root_ref, "dependsOn": component_refs},
            *[
                {
                    "ref": f"pkg:pypi/{row['normalized_name']}@{row['version']}",
                    "dependsOn": [
                        f"pkg:pypi/{name}@{dependency_by_name[name]['version']}"
                        for name in row["requires"]
                        if name in dependency_by_name
                    ],
                }
                for row in dependencies
            ],
        ],
    }
    sbom_bytes = _json_bytes(sbom)
    record = {
        "schema_version": BUILD_PROVENANCE_SCHEMA_VERSION,
        "kind": "atlas-build-record",
        "application": {"name": APP_DISPLAY_NAME, "version": APP_VERSION},
        "source": {
            "commit": commit,
            "tree": tree,
            "dirty": _source_dirty(),
        },
        "builder": {
            "platform": system,
            "architecture": machine,
            "python": platform.python_version(),
            "python_implementation": platform.python_implementation(),
            "node": _node_version(),
            "source_date_epoch": epoch,
            "timestamp": timestamp,
        },
        "expected_artifacts": _artifact_names(
            APP_VERSION, system, machine),
        "transport_kernel": dict(transport_kernel) if transport_kernel else {
            "bundled": False, "reason": "this build did not compile it"},
        "dependencies": dependencies,
        "sbom": {
            "filename": SBOM_FILENAME,
            "format": "CycloneDX", "spec_version": "1.5",
            "sha256": hashlib.sha256(sbom_bytes).hexdigest(),
        },
        "reproducibility": {
            "timestamp_source": (
                "SOURCE_DATE_EPOCH or source commit timestamp"),
            "dependency_versions_exact": True,
            "dependency_content_fingerprints": True,
            "source_commit_recorded": commit != "unknown",
        },
    }
    return sbom, record


LOCK_FILE = ROOT / "desktop" / "build" / "lock-py314.txt"


def locked_requirements(lock: Path = LOCK_FILE) -> list[tuple[Requirement, tuple[str, ...]]]:
    """Read version pins and SHA-256 hashes from pip's continued records.

    Legacy version-only locks remain readable for historical provenance. Hash
    enforcement belongs to the release install entrypoint and pip itself.
    """
    records = []
    pending = ""
    for raw in Path(lock).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        continued = line.endswith("\\")
        pending += " " + (line[:-1].rstrip() if continued else line)
        if continued:
            continue
        logical, pending = pending.strip(), ""
        if logical.startswith("-"):
            raise RuntimeError(f"{lock.name} contains an unsupported lock directive: {logical}")
        hashes = tuple(re.findall(r"(?:^|\s)--hash=sha256:([0-9a-fA-F]{64})(?=\s|$)", logical))
        requirement_text = re.sub(r"(?:^|\s)--hash=sha256:[0-9a-fA-F]{64}(?=\s|$)", "", logical).strip()
        if "--hash" in requirement_text:
            raise RuntimeError(f"{lock.name} contains an invalid SHA-256 hash")
        requirement = Requirement(requirement_text)
        specifiers = list(requirement.specifier)
        if (requirement.url or len(specifiers) != 1 or specifiers[0].operator != "=="
                or "*" in specifiers[0].version):
            raise RuntimeError(f"{lock.name} must pin exactly: {requirement_text}")
        records.append((requirement, tuple(value.lower() for value in hashes)))
    if pending:
        raise RuntimeError(f"{lock.name} has an unfinished continued requirement")
    return records


def locked_versions(lock: Path = LOCK_FILE, *,
                    environment: dict | None = None) -> dict[str, str]:
    """The exact version the lock names for each package on this platform.

    The lock is resolved once for macOS, Windows and Linux together
    (``scripts/lock_release_dependencies.sh``); each line's marker says which
    platforms it applies to.
    """
    environment = environment or default_environment()
    pins = {}
    for requirement, _hashes in locked_requirements(lock):
        if requirement.marker and not requirement.marker.evaluate(environment):
            continue
        (pin,) = requirement.specifier
        name = _normalized_name(requirement.name)
        if name in pins and pins[name] != pin.version:
            raise RuntimeError(f"{lock.name} contains conflicting pins for {name}")
        pins[name] = pin.version
    return pins


def verify_locked_environment(lock: Path = LOCK_FILE) -> dict[str, str]:
    """Refuse to freeze unless every locked package is installed at its pin.

    The constraints file pins the direct inputs; everything they pull in
    (pyobjc on macOS, pythonnet on Windows, Qt on Linux, contourpy, fonttools
    ...) would otherwise float to whatever was newest on the day of the build,
    so two build machines could package different libraries from one tag.
    """
    pins = locked_versions(lock)
    wrong = []
    for name, version in sorted(pins.items()):
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            wrong.append(f"{name} is not installed (lock: {version})")
            continue
        if installed != version:
            wrong.append(f"{name} {installed} (lock: {version})")
    if wrong:
        raise RuntimeError(
            "The build environment does not match desktop/build/lock-py314.txt: "
            + "; ".join(wrong)
            + ". Install it with: python -m pip install -r desktop/build/requirements.txt")
    return pins


def write_build_provenance(destination: Path, *,
                           require_installed: bool = False,
                           transport_kernel: dict | None = None) -> tuple[Path, Path]:
    """Atomically write the two documents consumed by PyInstaller."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    sbom, record = build_documents(require_installed=require_installed,
                                   transport_kernel=transport_kernel)
    paths = []
    for filename, payload in (
            (SBOM_FILENAME, sbom), (BUILD_RECORD_FILENAME, record)):
        target = destination / filename
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_bytes(_json_bytes(payload))
        temporary.replace(target)
        paths.append(target)
    return paths[0], paths[1]


def verify_build_provenance(directory: Path) -> dict:
    """Validate a bundled record and its exact CycloneDX payload."""
    directory = Path(directory)
    sbom_path = directory / SBOM_FILENAME
    record_path = directory / BUILD_RECORD_FILENAME
    if not sbom_path.is_file() or not record_path.is_file():
        raise RuntimeError(
            f"Build provenance is incomplete under {directory}")
    sbom_bytes = sbom_path.read_bytes()
    sbom = json.loads(sbom_bytes)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if record.get("schema_version") != BUILD_PROVENANCE_SCHEMA_VERSION:
        raise RuntimeError("Unsupported CartoVox build-record schema")
    if sbom.get("bomFormat") != "CycloneDX" or sbom.get("specVersion") != "1.5":
        raise RuntimeError("Unsupported or malformed CycloneDX SBOM")
    expected = str((record.get("sbom") or {}).get("sha256") or "")
    actual = hashlib.sha256(sbom_bytes).hexdigest()
    if expected != actual:
        raise RuntimeError("Build-record SBOM digest does not match bundled SBOM")
    return {"record": record, "sbom": sbom}
