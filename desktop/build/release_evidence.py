"""Bind CartoVox release evidence to one exact source candidate.

The source gate, browser run, scientific review and native package checks are
useful independently.  A release decision needs the stronger statement that
all of them describe the same clean commit and tree, and that none of the
mandatory phases or supported artifacts is merely absent.  This module builds
that review document without publishing, tagging or modifying release state.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import platform
from pathlib import Path
import re
import subprocess
from typing import Any

from desktop.build.release_checksums import (
    desktop_matrix_names,
    portable_linux_name,
)
from desktop.version import RELEASE_VERSION_RE, APP_VERSION, version_tuple


ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = 1

SOURCE_REPORTS = (
    Path("out/release-gate/release-start.json"),
    Path("out/local-ci/source-validation.json"),
)
BROWSER_REPORT = Path("out/local-ci/local-ci.json")
MANUAL_GATE_REPORTS = {
    "production_science": (
        "production-science.json",
        "cartovox-production-science",
    ),
    "recovery_and_upgrade": (
        "recovery-and-upgrade.json",
        "cartovox-recovery-and-upgrade",
    ),
    "destination_interoperability": (
        "destination-interoperability.json",
        "cartovox-destination-interoperability",
    ),
    "distribution_decisions": (
        "distribution-decisions.json",
        "cartovox-distribution-decisions",
    ),
}

INTEROPERABILITY_DESTINATIONS = frozenset({
    "ellipsus_transfer",
    "foundry_vtt",
    "geojson_map",
    "obsidian_vault",
    "pdf_atlas",
    "project_backup",
    "scene_tree",
    "scrivener_transfer",
    "svg_map",
    "terrain_obj",
    "terrain_stl",
    "universal_vtt",
})
DISTRIBUTION_DECISIONS = frozenset({
    "artifact_matrix",
    "linux_delivery_modes",
    "linux_qt_licensing",
    "native_platform_verification",
    "publication_boundary",
    "signing_and_architecture",
})
DEPENDENCY_INPUTS = (
    Path("requirements.txt"),
    Path("requirements-test.txt"),
    Path("desktop/requirements.txt"),
    Path("desktop/build/requirements.txt"),
    Path("desktop/build/requirements.in"),
    Path("desktop/build/constraints-py314.txt"),
    Path("desktop/build/lock-py314.txt"),
    Path("desktop/build/versions-py314.txt"),
    Path("tools/atlas-editor/package-lock.json"),
    Path("tools/three-bundle/package-lock.json"),
)


class EvidenceError(RuntimeError):
    """Candidate evidence could not be read safely."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git(root: Path, *arguments: str, required: bool = True) -> str | None:
    try:
        result = subprocess.run(
            ["git", *arguments], cwd=root, capture_output=True, text=True,
            check=False,
        )
    except OSError as exc:
        if required:
            raise EvidenceError(
                f"git {' '.join(arguments)} could not run: {exc}") from exc
        return None
    value = (result.stdout or "").strip()
    if result.returncode == 0:
        return value
    if required:
        detail = (result.stderr or "").strip()
        raise EvidenceError(
            f"git {' '.join(arguments)} failed"
            + (f": {detail}" if detail else ""))
    return None


def source_snapshot(root: Path = ROOT, *, tag: str | None = None) -> dict:
    """Return the source identity every release report must carry."""
    root = Path(root)
    status = _git(root, "status", "--porcelain", "--untracked-files=all") or ""
    upstream = _git(
        root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}",
        required=False,
    )
    tag_commit = None
    tag_object_type = None
    if tag:
        tag_commit = _git(root, "rev-parse", "--verify", f"{tag}^{{}}",
                          required=False)
        tag_object_type = _git(root, "cat-file", "-t", tag, required=False)
    return {
        "commit": _git(root, "rev-parse", "HEAD"),
        "tree": _git(root, "rev-parse", "HEAD^{tree}"),
        "branch": _git(root, "branch", "--show-current") or "",
        "dirty": bool(status),
        "changes": status.splitlines(),
        "upstream": upstream,
        "upstream_commit": (
            _git(root, "rev-parse", upstream, required=False)
            if upstream else None),
        "tag": tag,
        "tag_commit": tag_commit,
        "tag_object_type": tag_object_type,
    }


def _path_record(root: Path, path: Path) -> dict:
    target = root / path
    if not target.is_file() or target.is_symlink():
        return {"path": path.as_posix(), "status": "missing"}
    return {
        "path": path.as_posix(),
        "status": "present",
        "bytes": target.stat().st_size,
        "sha256": file_sha256(target),
    }


def _source_matches(payload: dict, source: dict) -> tuple[bool, str]:
    recorded = payload.get("source")
    if not isinstance(recorded, dict):
        return False, "report does not record its source identity"
    if recorded.get("commit") != source["commit"]:
        return False, "report belongs to another commit"
    if recorded.get("tree") != source["tree"]:
        return False, "report belongs to another source tree"
    if recorded.get("dirty") is not False:
        return False, "report was produced from a dirty source tree"
    return True, ""


def _reported_artifact_matches(root: Path, artifact: dict) -> bool:
    """Confirm a report still describes the retained regular file it opened."""
    relative = artifact.get("path")
    if not isinstance(relative, str) or not relative:
        return False
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        return False
    target = root / path
    return (
        target.is_file()
        and not target.is_symlink()
        and artifact.get("bytes") == target.stat().st_size
        and artifact.get("sha256") == file_sha256(target)
    )


def _load_report(root: Path, relative: Path, source: dict) -> tuple[dict | None, str]:
    target = root / relative
    if not target.is_file() or target.is_symlink():
        return None, "report is missing"
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"report is unreadable: {exc}"
    if not isinstance(payload, dict):
        return None, "report root is not an object"
    matches, detail = _source_matches(payload, source)
    if not matches:
        return None, detail
    return payload, ""


def _gate_record(root: Path, relative: Path, *, status: str,
                 detail: str = "", payload: dict | None = None) -> dict:
    record = {"report": relative.as_posix(), "status": status}
    target = root / relative
    if target.is_file() and not target.is_symlink():
        record.update({
            "bytes": target.stat().st_size,
            "sha256": file_sha256(target),
        })
    if payload:
        record["generated_at"] = payload.get("generated_at")
    if detail:
        record["detail"] = detail
    return record


def _source_gate_result(root: Path, source: dict) -> dict:
    failures = []
    for relative in SOURCE_REPORTS:
        payload, detail = _load_report(root, relative, source)
        if payload is None:
            failures.append(f"{relative}: {detail}")
            continue
        valid = (payload.get("kind") == "atlas-professionalization-source-gate"
                 and payload.get("mode") == "full"
                 and payload.get("passed") is True)
        if valid:
            return _gate_record(
                root, relative, status="passed", payload=payload)
        failures.append(f"{relative}: full source gate did not pass")
    return {
        "status": "missing" if all("missing" in row for row in failures)
        else "failed",
        "reports": [path.as_posix() for path in SOURCE_REPORTS],
        "detail": "; ".join(failures),
    }


def source_gate_waiver_path(version: str) -> Path:
    return (Path("desktop/dist/releases") / f"v{version}" / "evidence"
            / "source-full-owner-waiver.json")


def _source_gate(root: Path, source: dict, version: str) -> dict:
    observed = _source_gate_result(root, source)
    relative = source_gate_waiver_path(version)
    if not (root / relative).exists() and not (root / relative).is_symlink():
        return observed
    payload, detail = _load_report(root, relative, source)
    try:
        recorded_at = datetime.fromisoformat((payload or {}).get("recorded_at", ""))
        dated = recorded_at.tzinfo is not None
    except (TypeError, ValueError):
        dated = False
    valid = (payload is not None
             and dated
             and payload.get("schema_version") == 1
             and payload.get("kind") == "cartovox-source-full-owner-waiver"
             and payload.get("version") == version
             and payload.get("gate") == "source_full"
             and all(isinstance(payload.get(key), str) and payload[key].strip()
                     for key in ("owner", "reason", "authorization_reference", "recorded_at")))
    if not valid:
        return {"status": "failed", "detail": "Invalid source gate owner waiver: "
                + (detail or "required provenance is missing"), "observed_gate": observed}
    waiver = _gate_record(root, relative, status="waived", payload=payload)
    waiver.update({key: payload[key] for key in
                   ("owner", "reason", "authorization_reference", "recorded_at")})
    if observed["status"] == "passed":
        return {**observed, "owner_waiver": waiver}
    return {"status": "waived", "detail": "Full source gate waived by the owner; "
            "this is not a passing test result", "owner_waiver": waiver,
            "observed_gate": observed}


def _browser_gate(root: Path, source: dict) -> dict:
    payload, detail = _load_report(root, BROWSER_REPORT, source)
    if payload is None:
        return _gate_record(
            root, BROWSER_REPORT,
            status="missing" if detail == "report is missing" else "failed",
            detail=detail,
        )
    phases = payload.get("phases") or []
    browser = next((row for row in phases if row.get("label") == "browser"), None)
    valid = (payload.get("kind") == "cartovox-local-ci"
             and payload.get("passed") is True
             and isinstance(browser, dict)
             and browser.get("status") == "passed"
             and browser.get("exit_code") == 0)
    return _gate_record(
        root, BROWSER_REPORT, status="passed" if valid else "failed",
        detail="" if valid else "complete browser phase did not pass",
        payload=payload,
    )


def _manual_gate(root: Path, relative: Path, kind: str, source: dict,
                 version: str) -> dict:
    payload, detail = _load_report(root, relative, source)
    if payload is None:
        return _gate_record(
            root, relative,
            status="missing" if detail == "report is missing" else "failed",
            detail=detail,
        )
    checks = payload.get("checks")
    valid = (
        payload.get("kind") == kind
        and payload.get("version") == version
        and payload.get("passed") is True
        and isinstance(checks, list)
        and bool(checks)
        and all(
            isinstance(check, dict) and check.get("status") == "passed"
            for check in checks
        )
        and (
            kind not in {
                "cartovox-recovery-and-upgrade",
                "cartovox-production-science",
                "cartovox-destination-interoperability",
            }
            or (payload.get("runtime") or {}).get("matches_release") is True
        )
    )
    if valid and kind == "cartovox-production-science":
        production = payload.get("production_world") or {}
        generated_source = production.get("source") or {}
        valid = (
            production.get("passed") is True
            and production.get("grid") == [1440, 720]
            and generated_source.get("commit") == source["commit"]
            and generated_source.get("tree") == source["tree"]
            and generated_source.get("dirty") is False
            and bool(production.get("simulation_state_sha256"))
        )
    if valid and kind == "cartovox-destination-interoperability":
        destinations = payload.get("destinations")
        identifiers = {
            row.get("id") for row in destinations
            if isinstance(row, dict)
        } if isinstance(destinations, list) else set()
        artifacts = [
            artifact
            for row in destinations or []
            if isinstance(row, dict)
            for artifact in row.get("artifacts") or []
        ] if isinstance(destinations, list) else []
        probe = payload.get("artifact_probe") or {}
        probe_source = probe.get("source") or {}
        valid = (
            identifiers == set(INTEROPERABILITY_DESTINATIONS)
            and len(destinations) == len(INTEROPERABILITY_DESTINATIONS)
            and all(
                isinstance(row, dict)
                and row.get("status") == "passed"
                and bool(row.get("consumer_check"))
                and bool(row.get("artifacts"))
                for row in destinations
            )
            and artifacts
            and all(
                isinstance(artifact, dict)
                and artifact.get("bytes", 0) > 0
                and isinstance(artifact.get("sha256"), str)
                and len(artifact["sha256"]) == 64
                and _reported_artifact_matches(root, artifact)
                for artifact in artifacts
            )
            and probe.get("passed") is True
            and probe_source.get("commit") == source["commit"]
            and probe_source.get("tree") == source["tree"]
            and probe_source.get("dirty") is False
        )
    if valid and kind == "cartovox-distribution-decisions":
        decisions = payload.get("decisions")
        identifiers = {
            row.get("id") for row in decisions
            if isinstance(row, dict)
        } if isinstance(decisions, list) else set()
        policy = payload.get("artifact_policy") or {}
        required = artifact_policy(root, version)
        valid = (
            identifiers == set(DISTRIBUTION_DECISIONS)
            and len(decisions) == len(DISTRIBUTION_DECISIONS)
            and all(
                isinstance(row, dict)
                and row.get("status") == "accepted"
                and bool(row.get("choice"))
                and bool(row.get("evidence"))
                for row in decisions
            )
            and sorted(policy.get("required_artifacts") or [])
            == required["required_artifacts"]
            and policy.get("windows_verification") == required["windows_verification"]
            and policy.get("platform_waivers", []) == required["platform_waivers"]
            and policy.get("waiver_sha256") == required.get("waiver_sha256")
            and policy.get("installer_channel") == "local_controlled_beta"
            and policy.get("source_host") == "git"
        )
    return _gate_record(
        root, relative, status="passed" if valid else "failed",
        detail="" if valid else (
            f"expected a version-matched passing {kind} report with explicit "
            "passing checks, required runtime proof, and complete specialized "
            "evidence"),
        payload=payload,
    )


def _control(status: bool, passed: str, failed: str) -> dict:
    return {"status": "passed" if status else "failed",
            "detail": passed if status else failed}


def expected_artifact_names(version: str) -> list[str]:
    names = desktop_matrix_names(version)
    names.add(portable_linux_name(version))
    return sorted(names)


def artifact_policy(root: Path, version: str) -> dict:
    """Apply only a reasoned, version-specific Windows distribution exclusion.

    The record is part of the candidate Git tree. Other gates and shipped
    artifacts keep all of their verification requirements.
    """
    path = Path(root) / '.github' / 'release-policy' / f'v{version}.json'
    waivers = []
    if path.exists():
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            waivers = value['platform_waivers']
            valid = (value.get('schema_version') == 1 and value.get('version') == version
                     and value.get('scope') == 'local_controlled_beta'
                     and isinstance(waivers, list) and len(waivers) == 1
                     and isinstance(waivers[0], dict) and waivers[0].get('platform') == 'windows'
                     and isinstance(waivers[0].get('reason'), str) and bool(waivers[0]['reason'].strip()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise EvidenceError(f'Invalid platform waiver: {path}') from error
        if not valid:
            raise EvidenceError(f'Invalid platform waiver: {path}')
    names = expected_artifact_names(version)
    if waivers:
        names = [name for name in names if not name.endswith('-Windows-Setup.exe')]
    policy = {'required_artifacts': names, 'platform_waivers': waivers,
              'windows_verification': 'excluded_from_release' if waivers else 'required_on_native_host',
              'installer_channel': 'local_controlled_beta', 'source_host': 'git'}
    if waivers:
        policy.update(waiver_path=str(path.relative_to(root)), waiver_sha256=file_sha256(path))
    return policy


def candidate_manifest_path(root: Path, version: str) -> Path:
    return (Path(root) / "desktop" / "dist" / "releases" / f"v{version}"
            / "candidate-manifest.json")


def manual_gate_report_paths(version: str) -> dict[str, tuple[Path, str]]:
    evidence_dir = (Path("desktop") / "dist" / "releases" / f"v{version}"
                    / "evidence")
    return {
        identifier: (evidence_dir / filename, kind)
        for identifier, (filename, kind) in MANUAL_GATE_REPORTS.items()
    }


def _artifact_verification(root: Path, report_path: Path, artifact: dict,
                           version: str, source: dict) -> dict:
    payload, detail = _load_report(root, report_path, source)
    if payload is None:
        return _gate_record(
            root, report_path,
            status="missing" if detail == "report is missing" else "failed",
            detail=detail,
        )
    recorded_artifact = payload.get("artifact") or {}
    build_record = payload.get("build_record") or {}
    if not isinstance(recorded_artifact, dict) or not isinstance(build_record, dict):
        return _gate_record(root, report_path, status="failed", detail="Malformed artifact receipt")
    build_source = build_record.get("source") or {}
    if (not isinstance(build_source, dict)
            or not isinstance(build_record.get("application") or {}, dict)
            or not isinstance(build_record.get("builder") or {}, dict)):
        return _gate_record(root, report_path, status="failed", detail="Malformed artifact build provenance")
    host = payload.get("verification_host") or {}
    verification = payload.get("verification") or {}
    family, native_kind = (
        (("Windows-",), "Windows installer") if artifact["name"].endswith("-Windows-Setup.exe") else
        (("macOS-", "Darwin-"), "macOS disk image") if artifact["name"].endswith(".dmg") else
        (("Linux-",), "Debian package") if artifact["name"].endswith(".deb") else
        (("Linux-",), "Linux AppImage") if artifact["name"].endswith(".AppImage") else
        (("Linux-",), "portable Linux bundle")
    )
    native = (isinstance(host, dict) and isinstance(verification, dict)
              and isinstance(host.get("platform"), str) and host["platform"].startswith(family)
              and verification.get("kind") == native_kind
              and isinstance(verification.get("checks"), list) and bool(verification["checks"])
              and all(isinstance(check, str) and check.strip() for check in verification["checks"]))
    if artifact["name"].endswith(".dmg") and version_tuple(version) >= (1, 1, 1):
        machine = (build_record.get("builder") or {}).get("architecture")
        expected = "x86_64" if artifact["name"].endswith("-x64.dmg") else "arm64"
        native = native and machine == expected
    valid = (
        payload.get("kind") == "cartovox-artifact-verification"
        and payload.get("passed") is True
        and recorded_artifact.get("name") == artifact["name"]
        and recorded_artifact.get("sha256") == artifact.get("sha256")
        and recorded_artifact.get("bytes") == artifact.get("bytes")
        and (build_record.get("application") or {}).get("version") == version
        and build_source.get("commit") == source["commit"]
        and build_source.get("tree") == source["tree"]
        and build_source.get("dirty") is False
        and bool((build_record.get("builder") or {}).get("python"))
        and isinstance(build_record.get("dependencies"), list)
        and native
    )
    record = _gate_record(
        root, report_path, status="passed" if valid else "failed",
        detail="" if valid else (
            "native artifact verification, digest, runtime provenance, or source does "
            "not match the candidate"),
        payload=payload,
    )
    if valid:
        record["build_record"] = build_record
        record["verification_host"] = host
        record["verification"] = verification
    return record


def build_candidate_manifest(version: str, *, root: Path = ROOT,
                             snapshot: dict | None = None) -> dict:
    """Build a truthful, incomplete-until-proven release certificate."""
    if not RELEASE_VERSION_RE.fullmatch(version):
        raise EvidenceError(f"Invalid candidate version: {version!r}")
    root = Path(root)
    tag = f"v{version}"
    source = snapshot or source_snapshot(root, tag=tag)
    controls = {
        "version_metadata": _control(
            version == APP_VERSION,
            f"APP_VERSION is {version}",
            f"candidate is {version}, but APP_VERSION is {APP_VERSION}",
        ),
        "main_branch": _control(
            source.get("branch") == "main", "candidate is on main",
            f"candidate is on {source.get('branch') or 'a detached HEAD'}",
        ),
        "clean_tree": _control(
            source.get("dirty") is False, "working tree is clean",
            "working tree contains uncommitted or untracked files",
        ),
        "synchronized_upstream": _control(
            bool(source.get("upstream"))
            and source.get("upstream_commit") == source.get("commit"),
            f"candidate matches {source.get('upstream')}",
            "candidate is not synchronized with its upstream",
        ),
        "annotated_exact_tag": _control(
            source.get("tag_commit") == source.get("commit")
            and source.get("tag_object_type") == "tag",
            f"annotated {tag} resolves to the candidate",
            f"annotated {tag} does not resolve to the candidate",
        ),
    }
    gates = {
        "source_full": _source_gate(root, source, version),
        "browser_full": _browser_gate(root, source),
    }
    from desktop.build.ancestor_gates import retained_qualification

    ancestor = retained_qualification(root, version, source)
    if ancestor and ancestor["status"] == "passed":
        for key in ("source_full", "browser_full"):
            if gates[key]["status"] != "passed":
                gates[key] = {"status": "passed", "report": ancestor["report"],
                              "basis": "frozen ancestor and release scope"}
    for identifier, (relative, kind) in manual_gate_report_paths(version).items():
        gates[identifier] = _manual_gate(root, relative, kind, source, version)

    release_dir = root / "desktop" / "dist" / "releases" / tag
    artifacts = []
    policy = artifact_policy(root, version)
    for name in policy['required_artifacts']:
        path = release_dir / "assets" / name
        record = {"name": name, "status": "missing"}
        if path.is_file() and not path.is_symlink():
            record.update({
                "status": "present", "bytes": path.stat().st_size,
                "sha256": file_sha256(path),
            })
        report_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", name)
        record["verification"] = _artifact_verification(
            root,
            Path("desktop/dist/releases") / tag / "evidence"
            / f"{report_name}.verification.json",
            record, version, source,
        )
        artifacts.append(record)

    inputs = [_path_record(root, path) for path in DEPENDENCY_INPUTS]
    complete = (
        all(row["status"] == "passed" for row in controls.values())
        and all(row["status"] == "passed" for row in gates.values())
        and all(row["status"] == "present"
                and row["verification"]["status"] == "passed"
                for row in artifacts)
        and all(row["status"] == "present" for row in inputs)
    )
    missing = [
        *[f"control:{name}" for name, row in controls.items()
          if row["status"] != "passed"],
        *[f"gate:{name}" for name, row in gates.items()
          if row["status"] != "passed"],
        *[f"artifact:{row['name']}" for row in artifacts
          if row["status"] != "present"],
        *[f"artifact-verification:{row['name']}" for row in artifacts
          if row["verification"]["status"] != "passed"],
        *[f"input:{row['path']}" for row in inputs
          if row["status"] != "present"],
    ]
    waived = [name for name, row in gates.items() if row["status"] == "waived"]
    checksum_blockers = [item for item in missing
                         if item != "gate:source_full" or "source_full" not in waived]
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "cartovox-release-candidate",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "version": version,
        "tag": tag,
        "source": source,
        "artifact_policy": policy,
        "review_runtime": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "python_implementation": platform.python_implementation(),
        },
        "dependency_inputs": inputs,
        "controls": controls,
        "gates": gates,
        **({"ancestor_gates": ancestor} if ancestor else {}),
        "artifacts": artifacts,
        "complete": complete,
        "missing_or_failed": missing,
        "waived_gates": waived,
        "checksums_eligible": not checksum_blockers,
        "checksum_blockers": checksum_blockers,
        "certification_status": ("complete" if complete else
                                 "owner_waived_source_gate" if not checksum_blockers
                                 else "incomplete"),
    }


def write_candidate_manifest(path: Path, manifest: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return path
