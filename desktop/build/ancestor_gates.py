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
SCOPE_REVIEW_PREFIX = "# release-scope "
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


def _diff_paths(root: Path, old: str, new: str) -> list[str]:
    raw = _git(root, "diff", "--name-only", "--no-renames", "-z", old, new) or ""
    return sorted(path for path in raw.split("\0") if path)


def _outside_release_copy(root: Path, old: str, new: str, version: str,
                          changed: list[str]) -> list[str]:
    allowed = RELEASE_COPY_FILES | {f".github/release-notes/v{version}.txt"}
    return [
        path for path in changed if path not in allowed
        and not re.fullmatch(r"docs/reference/[^/]+\.md", path)
        and not (path in RELEASE_DECLARATIONS and _release_data_only(root, path, old, new))
    ]


def _changed_release_paths(root: Path, ancestor: str, target: str, version: str) -> list[str]:
    _require_ancestor(root, ancestor, target)
    changed = _diff_paths(root, ancestor, target)
    rejected = _outside_release_copy(root, ancestor, target, version, changed)
    if not changed or rejected:
        raise EvidenceError(
            "Ancestor mode needs an exclusively release-copy diff. Outside that scope: "
            + (", ".join(rejected) or "the release diff is empty"))
    return changed


def _passed_command(row: dict) -> bool:
    return row.get("status") == "passed" and row.get("exit_code") == 0


def _source_report(root: Path, report: dict, mode: str, required: set[str]) -> dict:
    commands = report.get("commands") or ()
    if (report.get("kind") != "atlas-professionalization-source-gate"
            or report.get("mode") != mode or report.get("passed") is not True
            or not required <= {row.get("label") for row in commands}
            or not all(_passed_command(row) for row in commands)):
        raise EvidenceError("Ancestor source matrix has no complete passing report")
    return _revision(root, report)


def _unit_phase(report: dict) -> dict:
    phases = report.get("phases") or ()
    if (report.get("kind") != "cartovox-local-ci" or report.get("passed") is not True
            or len(phases) != 1 or phases[0].get("label") != "unit"
            or not _passed_command(phases[0]) or len(phases[0].get("junit", ())) != 1):
        raise EvidenceError("The failed source suite needs a passing unit replay receipt")
    return phases[0]


def _qualify_source(root: Path, reports: dict, results: dict[str, list[Path]]) -> tuple[dict, int]:
    original = reports["source"]
    replay = reports.get("source_replay")
    finish = reports.get("source_finish")
    if replay is None and finish is None:
        return _source_report(root, original, "full", FULL_SOURCE_CHECKS), 0
    if replay is None or finish is None:
        raise EvidenceError("A failed source suite requires both its replay and the final source checks")

    commands = original.get("commands") or ()
    blocked = [row for row in commands if not _passed_command(row)]
    finished = {row.get("label") for row in commands if _passed_command(row)}
    if (original.get("kind") != "atlas-professionalization-source-gate"
            or original.get("mode") != "full" or original.get("passed") is not False
            or original.get("browser_journeys_enabled") is not False
            or not {"python_compile", "code_quality"} <= finished
            or len(blocked) != 1 or blocked[0].get("label") != "pytest_full"
            or blocked[0].get("status") != "failed" or blocked[0].get("exit_code") != 1):
        raise EvidenceError("Source continuation requires a complete unit result with recorded failures")
    javascript = {label for label in finished if label.startswith("javascript:")}
    ancestor = _source_report(root, finish, "continuation",
                              (FULL_SOURCE_CHECKS - {"pytest_full"}) | javascript)
    if finish.get("browser_journeys_enabled") is not False or finish.get("junitxml"):
        raise EvidenceError("The source continuation must record the remaining checks separately")
    _require_ancestor(root, _revision(root, original)["commit"], ancestor["commit"])
    _unit_phase(replay)
    selection = replay.get("selection") or {}
    if (_revision(root, replay) != ancestor or selection.get("mode") != "rerun-failed"
            or selection.get("browser") or selection.get("no_longer_collected")):
        raise EvidenceError("The unit replay must select recorded failures on the tested ancestor")
    failed, passed = _outcomes([1], results["source"])
    replay_failed, replay_passed = _outcomes([0], results["source_replay"])
    if not failed or not passed or replay_failed or failed != replay_passed:
        raise EvidenceError("The unit replay must pass every originally failed unit case")
    return ancestor, len(failed)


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


def _outcomes(exit_codes: list[int], files: list[Path]) -> tuple[set, set]:
    if len(files) != len(exit_codes):
        raise EvidenceError("The gate receipt is missing a test result")
    failed, passed = set(), set()
    for exit_code, path in zip(exit_codes, files, strict=True):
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
        if (bool(failures) != (exit_code == 1) or (exit_code == 0 and not rows)):
            raise EvidenceError(f"JUnit report {path} disagrees with its recorded outcome")
    return failed, passed - failed


def _range_commits(root: Path, spec: object) -> list[str | None]:
    if not isinstance(spec, str) or spec.count("..") != 1:
        return []
    return [_git(root, "rev-parse", "--verify", "--end-of-options", f"{part}^{{commit}}",
                 required=False) for part in spec.split("..")]


def _reviewed_scope(path: Path | None, selection: dict, changed: list[str]) -> dict:
    if path is None or not path.is_file() or path.is_symlink():
        raise EvidenceError("The explicit merge receipt needs its reviewed scope file")
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    except OSError as exc:
        raise EvidenceError(f"Could not read the reviewed scope: {path}") from exc
    headers = [line.removeprefix(SCOPE_REVIEW_PREFIX) for line in lines
               if line.startswith(SCOPE_REVIEW_PREFIX)]
    if len(headers) != 1:
        raise EvidenceError("The reviewed scope needs one reason and changed-path coverage map")
    review = json.loads(headers[0])
    reason, coverage = review.get("reason"), review.get("coverage")
    selected = {*selection.get("unit", ()), *selection.get("browser", ())}
    listed = {line for line in lines if line and not line.startswith("#")}
    if listed != selected:
        raise EvidenceError("The reviewed test list differs from the scope the gate ran")
    if not isinstance(reason, str) or not reason.strip() or not isinstance(coverage, dict):
        raise EvidenceError("The reviewed scope needs a reason and changed-path coverage")
    if set(coverage) != set(changed):
        raise EvidenceError("The reviewed scope must map every changed path")
    selected_files = {entry.partition("::")[0] for entry in selected}
    for name, tests in coverage.items():
        if not isinstance(tests, list) or not tests or not set(tests) <= selected_files:
            raise EvidenceError(f"The reviewed scope needs a selected test file for {name}")
    return {"reason": reason, "coverage": coverage}


def _merge_receipt(root: Path, report: dict, parent: str, source: dict,
                   changed: list[str], label: str, scope_file: Path | None) -> dict | None:
    selection = report.get("selection") or {}
    expected = {kind for kind in ("unit", "browser") if selection.get(kind)}
    phases = report.get("phases") or ()
    matches, message = _source_matches(report, source)
    if not matches:
        raise EvidenceError(f"{label}: {message}")
    if (report.get("kind") != "cartovox-local-ci" or report.get("passed") is not True
            or selection.get("mode") != "merge"
            or _range_commits(root, selection.get("range")) != [parent, source["commit"]]
            or sorted(selection.get("changed") or ()) != changed
            or not expected or len(phases) != len(expected)
            or {row.get("label") for row in phases} != expected
            or not all(_passed_command(row) for row in phases)):
        raise EvidenceError(f"{label} needs its own complete passing merge receipt")
    return _reviewed_scope(scope_file, selection, changed) if selection.get("scope") else None


def _code_receipts(root: Path, old: str, new: str, version: str, reports: dict,
                   scopes: dict[str, Path]) -> list[dict]:
    supplied = {}
    for role, report in reports.items():
        if not role.startswith("code_"):
            continue
        source = _revision(root, report)
        commit = source["commit"]
        if commit in supplied:
            raise EvidenceError(f"More than one code receipt was supplied for {commit}")
        supplied[commit] = (role, source, report)

    qualified = []
    history = _git(root, "rev-list", "--parents", "--topo-order", "--reverse", f"{old}..{new}") or ""
    for row in history.splitlines():
        commit, *parents = row.split()
        if not parents:
            raise EvidenceError(f"Code receipt for {commit} has no parent to compare")
        parent = parents[0]
        changed = _diff_paths(root, parent, commit)
        code = _outside_release_copy(root, parent, commit, version, changed)
        if not code:
            continue
        if commit not in supplied:
            raise EvidenceError(f"Code commit {commit} needs a scoped merge receipt for " + ", ".join(code))
        role, source, report = supplied.pop(commit)
        review = _merge_receipt(root, report, parent, source, changed,
                                f"Code commit {commit}", scopes.get(role))
        step = {"commit": commit, "tree": source["tree"], "parent": parent,
                "changed_paths": changed, "report_role": role}
        if review is not None:
            step["scope_review"] = review
        qualified.append(step)
    if supplied:
        raise EvidenceError("Code receipts were supplied outside the required commits: " + ", ".join(supplied))
    return qualified


def _validate(root: Path, version: str, target: dict, reports: dict,
              test_results: dict[str, list[Path]], scopes: dict[str, Path]) -> dict:
    ancestor, unit_replayed = _qualify_source(root, reports, test_results)
    old, new = ancestor["commit"], target["commit"]
    _require_ancestor(root, old, new)
    code_receipts = _code_receipts(root, old, new, version, reports, scopes)
    changed = (_diff_paths(root, old, new) if code_receipts
               else _changed_release_paths(root, old, new, version))
    browser = reports["browser"]
    original = _revision(root, browser)["commit"]
    _require_ancestor(root, original, old)
    selection = browser.get("selection") or {}
    if (selection.get("mode") != "round" or selection.get("viewports") != "all"
            or selection.get("feature_baselines") is not True):
        raise EvidenceError("The original browser report must cover the full round and visual baselines")
    phase = _browser_phase(browser)
    failed, passed = _outcomes([row["exit_code"] for row in phase["shards"]], test_results["browser"])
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
        replay_shards = _browser_phase(replay)["shards"]
        replay_failed, replay_passed = _outcomes([row["exit_code"] for row in replay_shards],
                                                 test_results["browser_replay"])
        if replay_failed or not failed <= replay_passed:
            raise EvidenceError("The ancestor replay did not pass every failed browser case")

    tag_review = _merge_receipt(root, reports["scoped"], old, target, changed, "Tagged diff",
                                scopes.get("scoped"))
    summary = {"ancestor": ancestor, "changed_paths": changed, "browser_base_commit": original,
               "browser_failures_replayed": len(failed)}
    if unit_replayed:
        summary["unit_failures_replayed"] = unit_replayed
    if code_receipts:
        summary["code_receipts"] = code_receipts
    if tag_review is not None:
        summary["tag_scope_review"] = tag_review
    return summary


def _check_replay_origin(paths: dict[str, Path], reports: dict) -> None:
    for label in ("browser", "source"):
        replay = reports.get(label + "_replay")
        if replay is None:
            continue
        origin = (replay.get("selection") or {}).get("from")
        if not isinstance(origin, str) or Path(origin).resolve() != paths[label].resolve():
            raise EvidenceError(f"The {label} replay did not select failures from the supplied report")


def attach_reports(root: Path, version: str, target: dict, paths: dict[str, Path],
                   *, persist: bool) -> dict:
    """Validate reports before start, then retain their exact bytes and identities."""
    try:
        reports = {role: _read(path) for role, path in paths.items()}
        _check_replay_origin(paths, reports)
        browser_files = {role: [Path(path) for path in _browser_phase(report)["junit"]]
                         for role, report in reports.items() if role.startswith("browser")}
        unit_files = {}
        if "source_replay" in reports:
            unit_files = {"source": [Path(reports["source"]["junitxml"])],
                          "source_replay": [Path(_unit_phase(reports["source_replay"])["junit"][0])]}
        scopes = {role: Path(scope) for role, report in reports.items()
                  if (role == "scoped" or role.startswith("code_"))
                  and (scope := (report.get("selection") or {}).get("scope"))}
        summary = _validate(root, version, target, reports, {**browser_files, **unit_files}, scopes)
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
        if unit_files:
            record["unit_junit"] = {role: [retain(path, f"{role}.xml") for path in files]
                                    for role, files in unit_files.items()}
        if scopes:
            record["scope_files"] = {role: retain(path, f"{role}-scope.txt")
                                     for role, path in scopes.items()}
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
        artifacts = {**record["browser_junit"], **record.get("unit_junit", {})}
        test_results = {role: [retained(artifact) for artifact in files]
                        for role, files in artifacts.items()}
        scopes = {role: retained(artifact) for role, artifact in record.get("scope_files", {}).items()}
        summary = _validate(root, version, target, reports, test_results, scopes)
        if any(record.get(key) != value for key, value in summary.items()):
            raise EvidenceError("The retained ancestor record disagrees with the gate reports")
        return {"status": "passed", "report": relative.as_posix(), **summary,
                "evidence": record["reports"]}
    except (EvidenceError, KeyError, TypeError, AttributeError, ValueError) as exc:
        return {"status": "failed", "report": relative.as_posix(), "detail": str(exc)}
