#!/usr/bin/env python3
"""Build, stage, certify and checksum a CartoVox desktop release on this machine.

The orchestrator is deliberately resumable. Each native build machine builds
and stages its own artifact from the same tagged source commit; any machine
holding every included installer can then certify the candidate and write
the checksum manifest that is shared with them. Distribution is by hand on
the CartoVox Discord: there is no release portal to publish to, and nothing
here reaches the network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.build.release_checksums import (
    MANIFEST_NAME,
    desktop_matrix_names,
    portable_linux_name, linux_appimage_name,
    verify_manifest,
    write_manifest,
)
from desktop.build.release_evidence import (
    artifact_policy,
    EvidenceError,
    build_candidate_manifest,
    candidate_manifest_path,
    source_snapshot,
    write_candidate_manifest,
    source_gate_waiver_path,
)
from desktop.version import RELEASE_VERSION_RE, APP_VERSION, RELEASE_NAME, installer_stem


RELEASE_ROOT = ROOT / "desktop" / "dist" / "releases"
# 2 dropped the repository and release URL of the retired public portal.
STATE_SCHEMA_VERSION = 2


class ReleaseError(RuntimeError):
    """A release invariant was not satisfied."""


@dataclass
class ReleaseState:
    schema_version: int
    version: str
    tag: str
    source_commit: str
    status: str
    started_at: str
    updated_at: str
    # Missing on legacy schema-2 states means unknown, never a past gate pass.
    source_gate: dict | None = None


@dataclass(frozen=True)
class ReleaseContext:
    version: str
    tag: str
    release_dir: Path
    asset_dir: Path
    download_dir: Path
    notes_file: Path
    state_file: Path


class Runner:
    """Small subprocess boundary that keeps commands inspectable and testable."""

    def __init__(self, *, dry_run: bool = False) -> None:
        self.dry_run = dry_run

    def run(
        self,
        command: Sequence[str | Path],
        *,
        capture: bool = False,
        check: bool = True,
        mutating: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        argv = [str(part) for part in command]
        print("+", shlex.join(argv), flush=True)
        if self.dry_run and mutating:
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.run(
            argv,
            cwd=ROOT,
            check=check,
            text=True,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
        )


def release_context(version: str = APP_VERSION) -> ReleaseContext:
    if not RELEASE_VERSION_RE.fullmatch(version):
        raise ReleaseError(f"Invalid release version: {version!r}")
    if version != APP_VERSION:
        raise ReleaseError(
            f"Requested release {version} does not match APP_VERSION {APP_VERSION}"
        )
    tag = f"v{version}"
    release_dir = RELEASE_ROOT / tag
    return ReleaseContext(
        version=version,
        tag=tag,
        release_dir=release_dir,
        asset_dir=release_dir / "assets",
        download_dir=release_dir / "downloaded-assets",
        notes_file=release_dir / "release-notes.md",
        state_file=release_dir / "release-state.json",
    )


def expected_asset_names(version: str = APP_VERSION) -> set[str]:
    names = desktop_matrix_names(version)
    names.add(portable_linux_name(version))
    return names


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_output(runner: Runner, *arguments: str, check: bool = True) -> str:
    result = runner.run(
        ["git", *arguments], capture=True, check=check, mutating=False
    )
    return (result.stdout or "").strip()


def _tag_commit(runner: Runner, tag: str) -> str:
    result = runner.run(
        ["git", "rev-parse", "--verify", f"{tag}^{{}}"],
        capture=True,
        check=False,
        mutating=False,
    )
    if result.returncode != 0:
        raise ReleaseError(
            f"Source tag {tag} does not exist. Commit the release and create its "
            "annotated tag before building installers."
        )
    return (result.stdout or "").strip()


def validate_source_checkout(
    context: ReleaseContext,
    runner: Runner,
    *,
    require_main: bool,
    require_head_at_tag: bool,
    require_synced: bool,
) -> str:
    dirty = _git_output(runner, "status", "--porcelain", "--untracked-files=all")
    if dirty:
        raise ReleaseError("The working tree must be clean before release work begins")

    head = _git_output(runner, "rev-parse", "HEAD")
    tag_commit = _tag_commit(runner, context.tag)
    if require_head_at_tag and head != tag_commit:
        raise ReleaseError(
            f"HEAD {head[:12]} is not the source tagged by {context.tag} "
            f"({tag_commit[:12]})"
        )

    if require_main:
        branch = _git_output(runner, "branch", "--show-current")
        if branch != "main":
            raise ReleaseError(f"Start releases from main, not {branch or 'detached HEAD'}")

    if require_synced:
        upstream_result = runner.run(
            ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
            capture=True,
            check=False,
            mutating=False,
        )
        if upstream_result.returncode != 0:
            raise ReleaseError("The release branch does not have an upstream")
        upstream = (upstream_result.stdout or "").strip()
        upstream_commit = _git_output(runner, "rev-parse", upstream)
        if head != upstream_commit:
            raise ReleaseError(
                f"HEAD {head[:12]} is not synchronized with {upstream} "
                f"({upstream_commit[:12]})"
            )
    return tag_commit


def release_notes_source(context: ReleaseContext) -> Path:
    source = ROOT / ".github" / "release-notes" / f"{context.tag}.txt"
    if not source.is_file():
        raise ReleaseError(f"Release notes are missing: {source}")
    text = source.read_text(encoding="utf-8")
    first = text.splitlines()[0]
    # From Delta V2 on the notes are titled by release name, not number.
    names = {context.version} | ({RELEASE_NAME} if context.version == APP_VERSION else set())
    if not any(name in first for name in names):
        raise ReleaseError(
            f"The first release-notes line must identify CartoVox {' or '.join(sorted(names))}"
        )
    return source


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_release_state(context: ReleaseContext, state: ReleaseState) -> None:
    context.release_dir.mkdir(parents=True, exist_ok=True)
    state.updated_at = _timestamp()
    temporary = context.state_file.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(asdict(state), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(context.state_file)


def load_release_state(context: ReleaseContext) -> ReleaseState | None:
    if not context.state_file.is_file():
        return None
    try:
        payload = json.loads(context.state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"Unreadable release state: {context.state_file}") from exc
    schema = payload.get("schema_version") if isinstance(payload, dict) else None
    if schema != STATE_SCHEMA_VERSION:
        raise ReleaseError(
            f"Release state schema {schema} predates the local release flow. "
            f"Remove {context.state_file} and run the release step again."
        )
    try:
        state = ReleaseState(**payload)
    except TypeError as exc:
        raise ReleaseError(f"Unreadable release state: {context.state_file}") from exc
    if state.source_gate is not None and not isinstance(state.source_gate, dict):
        raise ReleaseError(f"Unreadable source gate state: {context.state_file}")
    for expected, actual, label in (
        (context.version, state.version, "version"),
        (context.tag, state.tag, "tag"),
    ):
        if expected != actual:
            raise ReleaseError(
                f"Release state {label} is {actual!r}, expected {expected!r}"
            )
    return state


def ensure_release_state(
    context: ReleaseContext,
    source_commit: str,
    *,
    persist: bool = True,
) -> ReleaseState:
    state = load_release_state(context)
    if state is not None:
        if state.source_commit != source_commit:
            raise ReleaseError(
                "Release state belongs to another source commit: "
                f"{state.source_commit[:12]} != {source_commit[:12]}"
            )
        return state
    now = _timestamp()
    state = ReleaseState(
        schema_version=STATE_SCHEMA_VERSION,
        version=context.version,
        tag=context.tag,
        source_commit=source_commit,
        status="preparing",
        started_at=now,
        updated_at=now,
    )
    if persist:
        write_release_state(context, state)
    return state


def prepare_release_notes(
    context: ReleaseContext,
    source_commit: str,
    *,
    persist: bool = True,
    certification: dict | None = None,
) -> Path:
    source = release_notes_source(context)
    if not persist:
        return source
    text = source.read_text(encoding="utf-8").rstrip()
    marker = "Built from private development commit:"
    lines = [line for line in text.splitlines() if not line.startswith(marker)]
    rendered = "\n".join(lines).rstrip()
    if certification and "source_full" in certification.get("waived_gates", []):
        waiver = certification["gates"]["source_full"]["owner_waiver"]
        rendered += ("\n\nCertification: full source gate waived by the owner; full "
                     "certification remains incomplete. All other required candidate "
                     "evidence passed.\n"
                     f"Owner: {waiver['owner']}\nReason: {waiver['reason']}\n"
                     f"Authorization reference: {waiver['authorization_reference']}\n")
    rendered += f"\n\n{marker} {source_commit}\n"
    context.release_dir.mkdir(parents=True, exist_ok=True)
    context.notes_file.write_text(rendered, encoding="utf-8")
    return context.notes_file


def run_release_tests(runner: Runner) -> None:
    runner.run(
        [
            sys.executable, "scripts/run_professionalization_gate.py",
            "--full",
            "--report", "out/release-gate/release-start.json",
        ],
        mutating=True,
    )


def start_release(
    context: ReleaseContext,
    runner: Runner,
    *,
    skip_tests: bool,
    waiver_owner: str | None = None,
    waiver_reason: str | None = None,
    waiver_reference: str | None = None,
    ancestor_reports: dict[str, Path] | None = None,
) -> ReleaseState:
    """Open a release on the tagged main checkout: gate it, record it, render notes."""
    provenance = (waiver_owner, waiver_reason, waiver_reference)
    if skip_tests and not all(isinstance(value, str) and value.strip() for value in provenance):
        raise ReleaseError("--skip-tests requires explicit --waiver-owner, "
                           "--waiver-reason and --waiver-reference authorization")
    if not skip_tests and any(value is not None for value in provenance):
        raise ReleaseError("Owner waiver options require --skip-tests")
    if skip_tests and ancestor_reports is not None:
        raise ReleaseError("Passing ancestor reports cannot be combined with a source gate waiver")
    source_commit = validate_source_checkout(
        context,
        runner,
        require_main=True,
        require_head_at_tag=True,
        require_synced=True,
    )
    state = ensure_release_state(context, source_commit,
                                 persist=not runner.dry_run and ancestor_reports is None)
    if skip_tests:
        source_tree = _git_output(runner, "rev-parse", "HEAD^{tree}")
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source_tree):
            raise ReleaseError("Cannot bind source gate waiver to a valid Git tree")
        waiver = {
            "schema_version": 1, "kind": "cartovox-source-full-owner-waiver",
            "version": context.version, "gate": "source_full",
            "source": {"commit": source_commit, "tree": source_tree, "dirty": False},
            "owner": waiver_owner.strip(), "reason": waiver_reason.strip(),
            "authorization_reference": waiver_reference.strip(), "recorded_at": _timestamp(),
        }
        state.source_gate = {"status": "waiver-planned" if runner.dry_run else "waived",
                             "owner_waiver": waiver}
        if not runner.dry_run:
            # Resolve relative to this release context, including isolated tests.
            write_candidate_manifest(context.release_dir / "evidence" /
                                     source_gate_waiver_path(context.version).name, waiver)
    elif ancestor_reports is not None:
        from desktop.build.ancestor_gates import attach_reports, receipt_path

        target = source_snapshot(ROOT, tag=context.tag)
        if target["commit"] != source_commit or target["dirty"]:
            raise ReleaseError("The source checkout changed while opening the release")
        evidence = attach_reports(ROOT, context.version, target, ancestor_reports,
                                  persist=not runner.dry_run)
        state.source_gate = {
            "status": "ancestor-planned" if runner.dry_run else "passed-ancestor",
            "ancestor": evidence["ancestor"], "report": receipt_path(context.version).as_posix(),
        }
    else:
        run_release_tests(runner)
        state.source_gate = {"status": "planned" if runner.dry_run else "run-completed",
                             "report": "out/release-gate/release-start.json"}
    prepare_release_notes(
        context, source_commit, persist=not runner.dry_run
    )
    state.status = "started"
    if not runner.dry_run:
        write_release_state(context, state)
    return state


def stage_asset(
    context: ReleaseContext,
    source: Path,
    *,
    replace: bool,
) -> Path:
    source = Path(source).resolve()
    if not source.is_file() or source.is_symlink():
        raise ReleaseError(f"Release asset must be an ordinary file: {source}")
    if source.name not in expected_asset_names(context.version):
        expected = ", ".join(sorted(expected_asset_names(context.version)))
        raise ReleaseError(
            f"Unexpected release asset {source.name!r}; expected one of: {expected}"
        )
    context.asset_dir.mkdir(parents=True, exist_ok=True)
    destination = context.asset_dir / source.name
    same_artifact = False
    if destination.exists():
        if file_sha256(destination) == file_sha256(source):
            same_artifact = True
        if not replace:
            if not same_artifact:
                raise ReleaseError(
                    f"A different staged asset already exists: {destination}. "
                    "Use --replace only after rebuilding it deliberately."
                )
    if not same_artifact:
        shutil.copy2(source, destination)

    source_evidence = source.with_name(f"{source.name}.verification.json")
    evidence_dir = context.release_dir / "evidence"
    staged_evidence = evidence_dir / source_evidence.name
    if source_evidence.is_file() and not source_evidence.is_symlink():
        evidence_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_evidence, staged_evidence)
    elif not same_artifact:
        staged_evidence.unlink(missing_ok=True)
    return destination


def stage_assets(
    context: ReleaseContext,
    sources: Iterable[Path],
    *,
    replace: bool,
) -> list[Path]:
    staged = [stage_asset(context, path, replace=replace) for path in sources]
    if not staged:
        raise ReleaseError("No release assets were provided")
    return staged


def current_platform_asset_names(
    version: str,
    *,
    system: str | None = None,
    machine: str | None = None,
    portable: bool = False,
    appimage: bool = False,
) -> list[str]:
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    if appimage and (system != "linux" or portable or linux_appimage_name(version) not in desktop_matrix_names(version)):
        raise ReleaseError("--appimage requires a supported Linux release and a separate build from --portable")
    if portable and system != "linux":
        raise ReleaseError("--portable is valid only for the Linux build")
    if system == "darwin":
        from desktop.build.build import macos_architecture_tag
        try:
            arch = macos_architecture_tag(machine)
        except RuntimeError as exc:
            raise ReleaseError(str(exc)) from exc
        name = f"{installer_stem(version)}-macOS-{arch}.dmg"
        if name not in desktop_matrix_names(version):
            raise ReleaseError(f"CartoVox {version} has no installer for {machine} macOS")
        return [name]
    if system == "windows":
        if machine not in {"amd64", "x86_64"}:
            raise ReleaseError("CartoVox Windows releases require x64 Windows")
        return [f"{installer_stem(version)}-Windows-Setup.exe"]
    if system == "linux":
        if machine not in {"amd64", "x86_64"}:
            raise ReleaseError("CartoVox Linux releases require x64 Linux")
        if appimage:
            return [linux_appimage_name(version)]
        if portable:
            return [portable_linux_name(version)]
        return [f"{installer_stem(version)}-Linux-x64.deb"]
    raise ReleaseError(f"Unsupported release platform: {system}")


def build_current_platform(
    context: ReleaseContext,
    runner: Runner,
    *,
    portable: bool,
    skip_freeze: bool,
    appimage: bool = False,
) -> list[Path]:
    source_commit = validate_source_checkout(
        context,
        runner,
        require_main=False,
        require_head_at_tag=True,
        require_synced=False,
    )
    ensure_release_state(
        context, source_commit, persist=not runner.dry_run
    )
    names = current_platform_asset_names(context.version, portable=portable, appimage=appimage)
    command: list[str | Path] = [
        sys.executable,
        ROOT / "desktop" / "build" / "build.py",
    ]
    command.append("--linux-appimage" if appimage else "--linux-portable" if portable else "--installer")
    if skip_freeze:
        command.append("--skip-freeze")
    runner.run(command, mutating=True)
    if runner.dry_run:
        print("Would stage:", ", ".join(names))
        return []

    built = [ROOT / "desktop" / "dist" / "installers" / name for name in names]
    missing = [path for path in built if not path.is_file()]
    if missing:
        raise ReleaseError(
            "The platform build did not create: " + ", ".join(map(str, missing))
        )
    if appimage:
        runner.run([sys.executable, ROOT / "scripts" / "verify_installer.py", built[0]], mutating=True)
    if portable:
        runner.run(
            [
                sys.executable,
                ROOT / "desktop" / "build" / "verify_linux_compat.py",
                ROOT / "desktop" / "dist" / "app" / "CartoVox",
                "--max-glibc",
                "2.34",
            ],
            mutating=False,
        )
    return stage_assets(context, built, replace=True)


def staged_installer_assets(context: ReleaseContext) -> list[Path]:
    if not context.asset_dir.is_dir():
        return []
    allowed = set(artifact_policy(ROOT, context.version)['required_artifacts'])
    return sorted(
        path
        for path in context.asset_dir.iterdir()
        if path.name in allowed and path.is_file() and not path.is_symlink()
    )


def require_candidate_certificate(context: ReleaseContext, *, for_checksums: bool = False,
                                  persist: bool = True) -> dict:
    """Require complete evidence, or a source-only waiver for checksums."""
    manifest = build_candidate_manifest(context.version, root=ROOT)
    output = candidate_manifest_path(ROOT, context.version)
    if persist:
        write_candidate_manifest(output, manifest)
    eligible = manifest["complete"] or (for_checksums and manifest.get("checksums_eligible") is True)
    if not eligible:
        missing = ", ".join(manifest.get("checksum_blockers", manifest["missing_or_failed"])
                            if for_checksums else manifest["missing_or_failed"])
        raise ReleaseError(
            f"Candidate certificate is incomplete ({missing}). Review {output}"
        )
    return manifest


def write_release_checksums(
    context: ReleaseContext,
    runner: Runner,
) -> Path:
    """Write and verify SHA256SUMS.txt over the included staged installers.

    The manifest is what testers check a download against, so it is written
    only when all required proofs pass or only the full source gate carries a
    valid owner waiver. Required installers must be staged and the checksums
    are read back against the files before anything is announced.
    """
    source_commit = validate_source_checkout(
        context,
        runner,
        require_main=False,
        require_head_at_tag=False,
        require_synced=False,
    )
    certificate = require_candidate_certificate(context, for_checksums=True,
                                                persist=not runner.dry_run)
    state = ensure_release_state(
        context, source_commit, persist=not runner.dry_run
    )
    installers = staged_installer_assets(context)
    try:
        expected = set(artifact_policy(ROOT, context.version)['required_artifacts'])
        present = {path.name for path in installers}
        if present != expected:
            raise RuntimeError('Missing required installers: ' + ', '.join(sorted(expected - present)))
    except RuntimeError as exc:
        raise ReleaseError(str(exc)) from exc
    manifest = context.asset_dir / MANIFEST_NAME
    if runner.dry_run:
        print("Would write and verify", manifest)
        return manifest
    prepare_release_notes(context, source_commit, persist=True, certification=certificate)
    manifest = write_manifest(context.asset_dir, installers)
    try:
        verify_manifest(context.asset_dir, installers)
    except RuntimeError as exc:
        raise ReleaseError(str(exc)) from exc
    state.status = ("ready-to-share-with-source-waiver"
                    if "source_full" in certificate.get("waived_gates", []) else "ready-to-share")
    write_release_state(context, state)
    return manifest


def print_status(context: ReleaseContext, runner: Runner) -> None:
    state = load_release_state(context)
    print(f"CartoVox {context.version} ({context.tag})")
    print(f"Local state: {state.status if state else 'not started'}")
    print(f"Source gate start record: {(state.source_gate or {}).get('status', 'unknown') if state else 'unknown'}")
    local_names = {path.name for path in staged_installer_assets(context)}
    policy = artifact_policy(ROOT, context.version)
    for row in policy['platform_waivers']:
        print(f"  excluded {row['platform']}: {row['reason']}")
    for name in policy['required_artifacts']:
        print(f"  {'ready' if name in local_names else 'missing':7} {name}")
    manifest = context.asset_dir / MANIFEST_NAME
    print(f"  {'ready' if manifest.is_file() else 'missing':7} {MANIFEST_NAME}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-version", default=APP_VERSION)
    parser.add_argument("--dry-run", action="store_true")
    subparsers = parser.add_subparsers(dest="command", required=True)

    preflight = subparsers.add_parser("preflight", help="check tagged source state")
    preflight.add_argument("--require-main", action="store_true")
    preflight.add_argument("--require-synced", action="store_true")

    start = subparsers.add_parser(
        "start", help="gate the tagged main checkout and open the local release")
    start.add_argument("--skip-tests", action="store_true")
    start.add_argument("--waiver-owner", help="owner explicitly authorizing this source-gate waiver")
    start.add_argument("--waiver-reason", help="reason for waiving this full source gate")
    start.add_argument("--waiver-reference", help="reference to the owner's explicit authorization")
    start.add_argument("--ancestor-source-report", type=Path, help="original full source report for the frozen ancestor")
    start.add_argument("--ancestor-source-replay", type=Path, help="passing replay if the full source suite reported failed units")
    start.add_argument("--ancestor-source-finish", type=Path, help="passing --finish-source receipt after replaying failed units")
    start.add_argument("--ancestor-browser-report", type=Path, help="the frozen full browser round report")
    start.add_argument("--ancestor-browser-replay", type=Path, help="passing replay of the round's browser failures")
    start.add_argument("--ancestor-code-receipt", type=Path, action="append", default=[],
                       help="passing scoped merge receipt for one later code commit (repeat for each)")
    start.add_argument("--scoped-gate-report", type=Path, help="passing merge gate for the complete diff on the tag")

    build = subparsers.add_parser("build", help="build and stage this host platform")
    linux_format = build.add_mutually_exclusive_group()
    linux_format.add_argument("--portable", action="store_true")
    linux_format.add_argument("--appimage", action="store_true")
    build.add_argument("--skip-freeze", action="store_true")

    stage = subparsers.add_parser("stage", help="copy existing installers into the release")
    stage.add_argument("assets", nargs="+", type=Path)
    stage.add_argument("--replace", action="store_true")

    subparsers.add_parser("status", help="show the local installer matrix")

    certify = subparsers.add_parser(
        "certify", help="account for every exact-candidate release gate"
    )
    certify.add_argument(
        "--allow-incomplete", action="store_true",
        help="write the truthful partial manifest without returning failure",
    )

    subparsers.add_parser(
        "checksums",
        help="write and verify SHA256SUMS.txt for a certified candidate's included installers",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    context = release_context(args.release_version)
    runner = Runner(dry_run=args.dry_run)
    try:
        if args.command == "preflight":
            commit = validate_source_checkout(
                context,
                runner,
                require_main=args.require_main,
                require_head_at_tag=True,
                require_synced=args.require_synced,
            )
            release_notes_source(context)
            print(f"Release preflight passed for {context.tag} at {commit}")
        elif args.command == "start":
            inputs = {"source": args.ancestor_source_report, "browser": args.ancestor_browser_report,
                      "scoped": args.scoped_gate_report}
            ancestor_reports = None
            replays = {"source_replay": args.ancestor_source_replay, "source_finish": args.ancestor_source_finish,
                       "browser_replay": args.ancestor_browser_replay,
                       **{f"code_{index}": path for index, path in enumerate(args.ancestor_code_receipt, 1)}}
            if any(inputs.values()) or any(replays.values()):
                if not all(inputs.values()):
                    raise ReleaseError("Ancestor mode requires the source, browser and scoped gate reports")
                ancestor_reports = {**inputs, **{role: path for role, path in replays.items() if path}}
            state = start_release(
                context,
                runner,
                skip_tests=args.skip_tests,
                waiver_owner=args.waiver_owner,
                waiver_reason=args.waiver_reason,
                waiver_reference=args.waiver_reference,
                ancestor_reports=ancestor_reports,
            )
            print(f"Release {context.tag} started locally ({state.status}); "
                  f"notes at {context.notes_file}")
        elif args.command == "build":
            staged = build_current_platform(
                context,
                runner,
                portable=args.portable, appimage=args.appimage,
                skip_freeze=args.skip_freeze,
            )
            for path in staged:
                print("Staged:", path)
        elif args.command == "stage":
            commit = validate_source_checkout(
                context,
                runner,
                require_main=False,
                require_head_at_tag=False,
                require_synced=False,
            )
            ensure_release_state(
                context, commit, persist=not runner.dry_run
            )
            if runner.dry_run:
                for source in args.assets:
                    if source.name not in expected_asset_names(context.version):
                        raise ReleaseError(f"Unexpected release asset: {source.name}")
                    print("Would stage:", source)
                staged = []
            else:
                staged = stage_assets(
                    context,
                    args.assets,
                    replace=args.replace,
                )
            for path in staged:
                print("Staged:", path)
        elif args.command == "status":
            print_status(context, runner)
        elif args.command == "certify":
            manifest = build_candidate_manifest(context.version, root=ROOT)
            output = candidate_manifest_path(ROOT, context.version)
            if not runner.dry_run:
                write_candidate_manifest(output, manifest)
            state = "COMPLETE" if manifest["complete"] else "INCOMPLETE"
            print(f"{state}: CartoVox {context.version} candidate evidence")
            print("Checksum eligibility:", "eligible" if manifest.get("checksums_eligible", manifest["complete"])
                  else "blocked")
            for gate in manifest.get("waived_gates", []):
                print(f"  - {gate}: waived by the owner; not passed")
            for item in manifest["missing_or_failed"]:
                print(f"  - {item}")
            print("Would write manifest:" if runner.dry_run else "Manifest:", output)
            if not manifest["complete"] and not args.allow_incomplete:
                return 1
        elif args.command == "checksums":
            manifest = write_release_checksums(context, runner)
            print("Checksums:", manifest)
            print("Share the included installers, release notes, candidate manifest and this file on Discord.")
            state = load_release_state(context)
            if state and state.status == "ready-to-share-with-source-waiver":
                print("Full source gate waived by the owner; full certification remains incomplete.")
        else:  # pragma: no cover - argparse enforces the command choices.
            raise ReleaseError(f"Unsupported command: {args.command}")
    except (ReleaseError, EvidenceError, subprocess.CalledProcessError) as exc:
        print(f"release error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
