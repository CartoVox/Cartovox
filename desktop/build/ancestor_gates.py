"""Verify a frozen gate and the release-only changes made after it."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
from shutil import copyfile
from xml.etree import ElementTree

from desktop.build.release_evidence import (
    EvidenceError, _git, _reported_artifact_matches, _source_matches, file_sha256,
    write_candidate_manifest,
)


KIND = "cartovox-ancestor-release-gates"
RELEASE_COPY_FILES = frozenset({
    "README.md", "docs/PERFORMANCE.md",
    "docs/scientific-evidence/v1-final-qualification-2026-11-20/README.md",
    "web/index.html", "web/whats-new.js", "web/create-workflow.js", "web/guided-tutorial.js",
    "tools/localisation/messages.tsv",
    *(f"web/locales/{language}.json" for language in ("de", "en", "es", "fr", "pl", "pt")),
})
FULL_SOURCE_CHECKS = {
    "python_compile", "code_quality", "pytest_full",
    "calibration_fast", "calibration_fast_worlds", "reproducibility",
}
RELEASE_DECLARATIONS = {
    "desktop/version.py": {"APP_VERSION", "APP_DISPLAY_NAME", "RELEASE_NAME"},
    "world/build_estimate.py": {"REFERENCE_SECONDS", "CLIMATE_WITHOUT_KERNEL", "PLATE_STAGE_SECONDS"},
    "world/example_world.py": {"COST"},
    "world/generation_preflight.py": {
        "REFERENCE_MEASURED", "REFERENCE_NOTE", "REFERENCE_NOTE_WITHOUT_KERNEL",
        "BASE_DURATION_SECONDS", "BASE_DURATION_SECONDS_WITHOUT_KERNEL", "PUBLICATION_REFERENCE_SECONDS",
    },
}


def receipt_path(version: str) -> Path:
    return Path("desktop/dist/releases") / f"v{version}" / "evidence" / "ancestor-gates.json"


def _read(path: Path) -> dict:
    try:
        if not path.is_file() or path.is_symlink():
            raise ValueError("a regular report file is required")
        payload = json.loads(path.read_bytes())
        if not isinstance(payload, dict):
            raise ValueError("report root is not an object")
        return payload
    except (OSError, ValueError) as exc:
        raise EvidenceError(f"{path}: {exc}") from exc


def _revision(root: Path, report: dict) -> dict:
    source = report.get("source")
    if not isinstance(source, dict):
        raise EvidenceError("Gate report is missing its source identity")
    commit = source.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise EvidenceError("Gate report has no full Git commit hash")
    tree = _git(root, "rev-parse", "--verify", f"{commit}^{{tree}}")
    if source.get("tree") != tree or source.get("dirty") is not False:
        raise EvidenceError(f"Gate report does not describe the clean tree at {commit}")
    return {"commit": commit, "tree": tree, "dirty": False}


def _require_ancestor(root: Path, old: str, new: str) -> None:
    if _git(root, "merge-base", "--is-ancestor", old, new, required=False) is None:
        raise EvidenceError(f"Gate commit {old} is not an ancestor of {new}")


class _ReferenceLiterals(ast.NodeTransformer):
    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        # Keep the expression, names, operators and dictionary keys intact.
        # Only copy and numeric data in the named declarations may differ.
        if type(node.value) in {int, float}:
            return ast.Constant(value=0)
        if isinstance(node.value, str):
            return ast.Constant(value="")
        return node

    def visit_Dict(self, node: ast.Dict) -> ast.Dict:
        node.values = [self.visit(value) for value in node.values]
        return node


def _release_data_only(root: Path, path: str, old: str, new: str) -> bool:
    def scrub(commit: str) -> str:
        syntax = ast.parse(_git(root, "show", f"{commit}:{path}") or "", filename=path)
        for node in syntax.body:
            target = node.target if isinstance(node, ast.AnnAssign) else None
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
            if (isinstance(target, ast.Name) and target.id in RELEASE_DECLARATIONS[path]
                    and node.value is not None):
                node.value = _ReferenceLiterals().visit(node.value)
        return ast.dump(syntax, include_attributes=False)

    try:
        return scrub(old) == scrub(new)
    except (EvidenceError, SyntaxError):
        return False


def _changed_release_paths(root: Path, ancestor: str, target: str, version: str) -> list[str]:
    _require_ancestor(root, ancestor, target)
    raw = _git(root, "diff", "--name-only", "--no-renames", "-z", ancestor, target) or ""
    changed = sorted(path for path in raw.split("\0") if path)
    allowed = RELEASE_COPY_FILES | {f".github/release-notes/v{version}.txt"}
    rejected = [
        path for path in changed if path not in allowed
        and not re.fullmatch(r"docs/reference/[^/]+\.md", path)
        and not (path in RELEASE_DECLARATIONS and _release_data_only(root, path, ancestor, target))
    ]
    if not changed or rejected:
        raise EvidenceError(
            "Ancestor mode needs an exclusively release-copy diff. Outside that scope: "
            + (", ".join(rejected) or "the release diff is empty"))
    return changed


def _source_report(root: Path, report: dict) -> dict:
    commands = report.get("commands") or ()
    passed = {row.get("label") for row in commands
              if row.get("status") == "passed" and row.get("exit_code") == 0}
    if (report.get("kind") != "atlas-professionalization-source-gate"
            or report.get("mode") != "full" or report.get("passed") is not True
            or not FULL_SOURCE_CHECKS <= passed
            or any(row.get("exit_code") != 0 for row in commands)):
        raise EvidenceError("Ancestor source matrix has no complete passing report")
    return _revision(root, report)


def _browser_phase(report: dict) -> dict:
    phase = next((row for row in report.get("phases", ()) if row.get("label") == "browser"), {})
    shards = phase.get("shards") or ()
    if (report.get("kind") != "cartovox-local-ci" or not shards
            or len(shards) != len(phase.get("junit", ()))
            or any(row.get("exit_code") not in {0, 1, 5} for row in shards)):
        raise EvidenceError("Browser gate has missing or interrupted shards")
    failed = any(row["exit_code"] == 1 for row in shards)
    if phase.get("exit_code") != int(failed) or phase.get("status") != ("failed" if failed else "passed"):
        raise EvidenceError("Browser gate status disagrees with its shards")
    return phase


def _outcomes(phase: dict, files: list[Path]) -> tuple[set, set]:
    if len(files) != len(phase["shards"]):
        raise EvidenceError("The browser receipt is missing a shard result")
    failed, passed = set(), set()
    for shard, path in zip(phase["shards"], files, strict=True):
        try:
            rows = list(ElementTree.parse(path).getroot().iter("testcase"))
        except (OSError, ElementTree.ParseError) as exc:
            raise EvidenceError(f"Unreadable JUnit report {path}: {exc}") from exc
        failures = 0
        for row in rows:
            key = (row.get("classname"), row.get("name"))
            if not all(key):
                raise EvidenceError(f"JUnit report {path} contains an unnamed test")
            if row.find("failure") is not None or row.find("error") is not None:
                failures += 1
                failed.add(key)
            elif row.find("skipped") is None:
                passed.add(key)
        if (bool(failures) != (shard["exit_code"] == 1)
                or (shard["exit_code"] == 0 and not rows)):
            raise EvidenceError(f"JUnit report {path} disagrees with its shard outcome")
    return failed, passed - failed


def _range_commits(root: Path, spec: object) -> list[str | None]:
    if not isinstance(spec, str) or spec.count("..") != 1:
        return []
    return [_git(root, "rev-parse", "--verify", "--end-of-options", f"{part}^{{commit}}",
                 required=False) for part in spec.split("..")]


def _validate(root: Path, version: str, target: dict, reports: dict,
              browser_files: dict[str, list[Path]]) -> dict:
    ancestor = _source_report(root, reports["source"])
    old, new = ancestor["commit"], target["commit"]
    changed = _changed_release_paths(root, old, new, version)
    browser = reports["browser"]
    original = _revision(root, browser)["commit"]
    _require_ancestor(root, original, old)
    selection = browser.get("selection") or {}
    if (selection.get("mode") != "round" or selection.get("viewports") != "all"
            or selection.get("feature_baselines") is not True):
        raise EvidenceError("The original browser report must cover the full round and visual baselines")
    phase = _browser_phase(browser)
    failed, passed = _outcomes(phase, browser_files["browser"])
    if not passed or not any(row["shard"] == "solo" for row in phase["shards"]):
        raise EvidenceError("The original browser report lacks passing cases or the timing group")
    if failed:
        replay = reports.get("browser_replay") or {}
        replay_selection = replay.get("selection") or {}
        if (_revision(root, replay) != ancestor or replay.get("passed") is not True
                or replay_selection.get("mode") != "rerun-failed"
                or replay_selection.get("feature_baselines") is not True
                or replay_selection.get("no_longer_collected")):
            raise EvidenceError("Failed browser tests need a strict passing replay on the ancestor")
        replay_failed, replay_passed = _outcomes(_browser_phase(replay), browser_files["browser_replay"])
        if replay_failed or not failed <= replay_passed:
            raise EvidenceError("The ancestor replay did not pass every failed browser case")

    scope = reports["scoped"]
    scope_selection = scope.get("selection") or {}
    expected_phases = {kind for kind in ("unit", "browser") if scope_selection.get(kind)}
    phases = scope.get("phases") or ()
    matches, message = _source_matches(scope, target)
    if not matches:
        raise EvidenceError(f"Release-only scoped receipt: {message}")
    if (scope.get("kind") != "cartovox-local-ci" or scope.get("passed") is not True
            or scope_selection.get("mode") != "merge" or scope_selection.get("scope")
            or _range_commits(root, scope_selection.get("range")) != [old, new]
            or sorted(scope_selection.get("changed") or ()) != changed
            or not expected_phases or {row.get("label") for row in phases} != expected_phases
            or any(row.get("exit_code") != 0 or row.get("status") != "passed" for row in phases)):
        raise EvidenceError("Release-only diff needs its own complete passing merge receipt")
    return {"ancestor": ancestor, "changed_paths": changed, "browser_base_commit": original,
            "browser_failures_replayed": len(failed)}


def _check_replay_origin(paths: dict[str, Path], reports: dict) -> None:
    replay = reports.get("browser_replay")
    if replay is None:
        return
    origin = (replay.get("selection") or {}).get("from")
    if not isinstance(origin, str) or Path(origin).resolve() != paths["browser"].resolve():
        raise EvidenceError("The browser replay did not select failures from the supplied round")


def attach_reports(root: Path, version: str, target: dict, paths: dict[str, Path],
                   *, persist: bool) -> dict:
    """Validate reports before start, then retain their exact bytes and identities."""
    try:
        reports = {role: _read(path) for role, path in paths.items()}
        _check_replay_origin(paths, reports)
        browser_files = {role: [Path(path) for path in _browser_phase(report)["junit"]]
                         for role, report in reports.items() if role.startswith("browser")}
        summary = _validate(root, version, target, reports, browser_files)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise EvidenceError(f"Invalid ancestor gate report: {exc}") from exc
    record = {"schema_version": 1, "kind": KIND, "source": target, **summary,
              "reports": {}, "browser_junit": {}}
    if persist:
        relative = receipt_path(version)
        folder = relative.parent / "ancestor-gate-reports"
        (root / folder).mkdir(parents=True, exist_ok=True)

        def retain(path: Path, name: str) -> dict:
            label = Path(name)
            digest = file_sha256(path)
            destination = folder / f"{label.stem}-{digest}{label.suffix}"
            target = root / destination
            artifact = {"path": destination.as_posix(), "bytes": path.stat().st_size, "sha256": digest}
            if not _reported_artifact_matches(root, artifact):
                temporary = target.with_suffix(".tmp")
                try:
                    copyfile(path, temporary)
                    if file_sha256(temporary) != digest:
                        raise EvidenceError(f"The report changed while it was being retained: {path}")
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
            return artifact

        record["reports"] = {role: retain(path, f"{role}.json") for role, path in paths.items()}
        record["browser_junit"] = {
            role: [retain(path, f"{role}-{index}.xml") for index, path in enumerate(files)]
            for role, files in browser_files.items()
        }
        write_candidate_manifest(root / relative, record)
    return record


def retained_qualification(root: Path, version: str, target: dict) -> dict | None:
    """Revalidate the ancestry, selected paths and all retained test evidence."""
    relative = receipt_path(version)
    if not (root / relative).exists() and not (root / relative).is_symlink():
        return None
    try:
        record = _read(root / relative)
        matches, message = _source_matches(record, target)
        if not matches or record.get("kind") != KIND or record.get("schema_version") != 1:
            raise EvidenceError(message or "Unrecognized ancestor receipt")

        def retained(artifact: dict) -> Path:
            if not _reported_artifact_matches(root, artifact):
                raise EvidenceError("The retained ancestor evidence was changed or removed")
            return root / artifact["path"]

        reports = {role: _read(retained(artifact)) for role, artifact in record["reports"].items()}
        browser_files = {role: [retained(artifact) for artifact in artifacts]
                         for role, artifacts in record["browser_junit"].items()}
        summary = _validate(root, version, target, reports, browser_files)
        if any(record.get(key) != value for key, value in summary.items()):
            raise EvidenceError("The retained ancestor record disagrees with the gate reports")
        return {"status": "passed", "report": relative.as_posix(), **summary,
                "evidence": record["reports"]}
    except (EvidenceError, KeyError, TypeError, AttributeError, ValueError) as exc:
        return {"status": "failed", "report": relative.as_posix(), "detail": str(exc)}
