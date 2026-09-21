#!/usr/bin/env python3
"""Build, stage, verify, and publish a CartoVox desktop release.

The orchestrator is deliberately resumable.  Each platform can build and upload
its own native artifact from the same tagged source commit; any machine with the
tagged checkout can then download the draft assets, create the shared checksum
manifest, and publish the verified release.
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
    portable_linux_name,
    release_assets,
    require_matrix,
    verify_manifest,
    write_manifest,
)
from desktop.build.release_evidence import (
    build_candidate_manifest,
    candidate_manifest_path,
    write_candidate_manifest,
)
from desktop.version import APP_VERSION


PUBLIC_RELEASE_REPOSITORY = "harsit14/FantasyMapGenerator-Beta"
RELEASE_ROOT = ROOT / "desktop" / "dist" / "releases"
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
STATE_SCHEMA_VERSION = 1


class ReleaseError(RuntimeError):
    """A release invariant was not satisfied."""


@dataclass
class ReleaseState:
    schema_version: int
    version: str
    tag: str
    repository: str
    source_commit: str
    status: str
    started_at: str
    updated_at: str
    release_url: str = ""


@dataclass(frozen=True)
class ReleaseContext:
    version: str
    tag: str
    repository: str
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


def release_context(
    version: str = APP_VERSION,
    repository: str = PUBLIC_RELEASE_REPOSITORY,
) -> ReleaseContext:
    if not VERSION_RE.fullmatch(version):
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
        repository=repository,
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
    if context.version not in text.splitlines()[0]:
        raise ReleaseError(
            f"The first release-notes line must identify CartoVox {context.version}"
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
        state = ReleaseState(**payload)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"Unreadable release state: {context.state_file}") from exc
    if state.schema_version != STATE_SCHEMA_VERSION:
        raise ReleaseError(
            f"Unsupported release-state schema {state.schema_version}"
        )
    for expected, actual, label in (
        (context.version, state.version, "version"),
        (context.tag, state.tag, "tag"),
        (context.repository, state.repository, "repository"),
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
        repository=context.repository,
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
) -> Path:
    source = release_notes_source(context)
    if not persist:
        return source
    text = source.read_text(encoding="utf-8").rstrip()
    marker = "Built from private development commit:"
    lines = [line for line in text.splitlines() if not line.startswith(marker)]
    rendered = "\n".join(lines).rstrip()
    rendered += f"\n\n{marker} {source_commit}\n"
    context.release_dir.mkdir(parents=True, exist_ok=True)
    context.notes_file.write_text(rendered, encoding="utf-8")
    return context.notes_file


def _gh_json(
    runner: Runner,
    command: Sequence[str | Path],
    *,
    check: bool = True,
) -> dict | list | None:
    result = runner.run(command, capture=True, check=check, mutating=False)
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout or "null")
    except json.JSONDecodeError as exc:
        raise ReleaseError(f"GitHub CLI returned invalid JSON for {command[1]}") from exc


def require_gh(runner: Runner) -> None:
    if shutil.which("gh") is None and not runner.dry_run:
        raise ReleaseError("GitHub CLI is required: https://cli.github.com/")
    if runner.dry_run:
        return
    result = runner.run(
        ["gh", "auth", "status", "--hostname", "github.com"],
        capture=True,
        check=False,
        mutating=False,
    )
    if result.returncode != 0:
        raise ReleaseError(
            "GitHub CLI is not authenticated. Run `gh auth login --hostname github.com` "
            "before starting or uploading a release."
        )


def release_info(
    context: ReleaseContext,
    runner: Runner,
) -> dict | None:
    command = [
        "gh",
        "release",
        "view",
        context.tag,
        "--repo",
        context.repository,
        "--json",
        "tagName,name,isDraft,isPrerelease,url,assets,targetCommitish",
    ]
    result = runner.run(
        command,
        capture=True,
        check=False,
        mutating=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or "").strip()
        normalized = detail.lower()
        if not detail or "release not found" in normalized or "http 404" in normalized:
            return None
        raise ReleaseError(
            f"Could not inspect {context.tag} in {context.repository}: {detail}"
        )
    try:
        payload = json.loads(result.stdout or "null")
    except json.JSONDecodeError as exc:
        raise ReleaseError("GitHub CLI returned invalid release JSON") from exc
    return payload if isinstance(payload, dict) else None


def ensure_remote_draft(context: ReleaseContext, runner: Runner) -> dict:
    info = release_info(context, runner)
    if info is None:
        raise ReleaseError(
            f"No {context.tag} draft exists in {context.repository}; run `start` first"
        )
    if not info.get("isDraft"):
        raise ReleaseError(f"{context.tag} is already published; refusing to replace it")
    if not info.get("isPrerelease"):
        raise ReleaseError(f"{context.tag} draft must remain marked as a pre-release")
    return info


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
) -> ReleaseState:
    source_commit = validate_source_checkout(
        context,
        runner,
        require_main=True,
        require_head_at_tag=True,
        require_synced=True,
    )
    if not skip_tests:
        run_release_tests(runner)
    require_gh(runner)
    state = ensure_release_state(
        context, source_commit, persist=not runner.dry_run
    )
    notes = prepare_release_notes(
        context, source_commit, persist=not runner.dry_run
    )
    title = f"CURRENT TESTER BUILD — CartoVox {context.tag}"
    info = release_info(context, runner) if not runner.dry_run else None
    if info is not None:
        if not info.get("isDraft"):
            raise ReleaseError(f"{context.tag} is already published")
        runner.run(
            [
                "gh",
                "release",
                "edit",
                context.tag,
                "--repo",
                context.repository,
                "--title",
                title,
                "--notes-file",
                notes,
                "--draft",
                "--prerelease",
            ],
            mutating=True,
        )
    else:
        runner.run(
            [
                "gh",
                "release",
                "create",
                context.tag,
                "--repo",
                context.repository,
                "--target",
                "main",
                "--title",
                title,
                "--notes-file",
                notes,
                "--draft",
                "--prerelease",
            ],
            mutating=True,
        )
    if not runner.dry_run:
        info = ensure_remote_draft(context, runner)
        state.release_url = str(info.get("url") or "")
    state.status = "draft"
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
) -> list[str]:
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    if portable and system != "linux":
        raise ReleaseError("--portable is valid only for the Linux build")
    if system == "darwin":
        if machine not in {"arm64", "aarch64"}:
            raise ReleaseError("CartoVox releases support Apple Silicon macOS only")
        return [f"CartoVox-{version}-macOS-arm64.dmg"]
    if system == "windows":
        if machine not in {"amd64", "x86_64"}:
            raise ReleaseError("CartoVox Windows releases require x64 Windows")
        return [f"CartoVox-{version}-Windows-Setup.exe"]
    if system == "linux":
        if machine not in {"amd64", "x86_64"}:
            raise ReleaseError("CartoVox Linux releases require x64 Linux")
        if portable:
            return [portable_linux_name(version)]
        return [f"CartoVox-{version}-Linux-x64.deb"]
    raise ReleaseError(f"Unsupported release platform: {system}")


def upload_assets(
    context: ReleaseContext,
    runner: Runner,
    paths: Iterable[Path],
) -> None:
    require_gh(runner)
    if not runner.dry_run:
        ensure_remote_draft(context, runner)
    assets = [Path(path) for path in paths]
    if not assets:
        raise ReleaseError("No staged assets are available to upload")
    runner.run(
        [
            "gh",
            "release",
            "upload",
            context.tag,
            *assets,
            "--repo",
            context.repository,
            "--clobber",
        ],
        mutating=True,
    )


def build_current_platform(
    context: ReleaseContext,
    runner: Runner,
    *,
    portable: bool,
    skip_freeze: bool,
    upload: bool,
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
    names = current_platform_asset_names(context.version, portable=portable)
    command: list[str | Path] = [
        sys.executable,
        ROOT / "desktop" / "build" / "build.py",
    ]
    command.append("--linux-portable" if portable else "--installer")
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
    if portable:
        runner.run(
            [
                sys.executable,
                ROOT / "desktop" / "build" / "verify_linux_compat.py",
                ROOT / "desktop" / "dist" / "app" / "CartoVox",
                "--max-glibc",
                "2.28",
            ],
            mutating=False,
        )
    staged = stage_assets(context, built, replace=True)
    if upload:
        upload_assets(context, runner, staged)
    return staged


def staged_installer_assets(context: ReleaseContext) -> list[Path]:
    if not context.asset_dir.is_dir():
        return []
    allowed = expected_asset_names(context.version)
    return sorted(
        path
        for path in context.asset_dir.iterdir()
        if path.name in allowed and path.is_file() and not path.is_symlink()
    )


def remote_asset_digests(info: dict) -> dict[str, str]:
    digests: dict[str, str] = {}
    for asset in info.get("assets") or []:
        name = str(asset.get("name") or "")
        digest = str(asset.get("digest") or "")
        if digest.startswith("sha256:"):
            digest = digest.removeprefix("sha256:")
        if name and digest:
            digests[name] = digest
    return digests


def verify_remote_assets(
    info: dict,
    local_paths: Iterable[Path],
    *,
    expected_names: set[str],
) -> None:
    local = {Path(path).name: file_sha256(Path(path)) for path in local_paths}
    actual_names = {str(asset.get("name") or "") for asset in info.get("assets") or []}
    actual_names.discard("")
    if actual_names != expected_names:
        missing = sorted(expected_names - actual_names)
        unexpected = sorted(actual_names - expected_names)
        details = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if unexpected:
            details.append("unexpected: " + ", ".join(unexpected))
        raise ReleaseError("Remote release asset matrix failed (" + "; ".join(details) + ")")
    digests = remote_asset_digests(info)
    missing_digests = sorted(expected_names - set(digests))
    if missing_digests:
        raise ReleaseError(
            "GitHub did not report SHA-256 digests for: " + ", ".join(missing_digests)
        )
    for name in sorted(expected_names):
        if name not in local:
            raise ReleaseError(f"Local verification copy is missing: {name}")
        if local[name] != digests[name]:
            raise ReleaseError(f"GitHub SHA-256 mismatch: {name}")


def _version_tuple(tag: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"v([0-9]+)\.([0-9]+)\.([0-9]+)", tag)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def previous_release_tag(current_tag: str, releases: Iterable[dict]) -> str | None:
    current = _version_tuple(current_tag)
    if current is None:
        raise ReleaseError(f"Invalid current release tag: {current_tag}")
    candidates: list[tuple[tuple[int, int, int], str]] = []
    for release in releases:
        if release.get("isDraft"):
            continue
        tag = str(release.get("tagName") or "")
        version = _version_tuple(tag)
        if version is not None and version < current:
            candidates.append((version, tag))
    return max(candidates)[1] if candidates else None


def require_candidate_certificate(context: ReleaseContext) -> dict:
    """Refuse publication unless every mandatory proof belongs to this source."""
    manifest = build_candidate_manifest(context.version, root=ROOT)
    output = candidate_manifest_path(ROOT, context.version)
    write_candidate_manifest(output, manifest)
    if not manifest["complete"]:
        missing = ", ".join(manifest["missing_or_failed"])
        raise ReleaseError(
            f"Candidate certificate is incomplete ({missing}). Review {output}"
        )
    return manifest


def finalize_release(
    context: ReleaseContext,
    runner: Runner,
    *,
    previous_tag: str | None,
    supersede_previous: bool,
) -> dict:
    source_commit = validate_source_checkout(
        context,
        runner,
        require_main=False,
        require_head_at_tag=False,
        require_synced=False,
    )
    require_candidate_certificate(context)
    state = ensure_release_state(
        context, source_commit, persist=not runner.dry_run
    )
    notes = prepare_release_notes(
        context, source_commit, persist=not runner.dry_run
    )
    require_gh(runner)
    draft = ensure_remote_draft(context, runner) if not runner.dry_run else None
    expected_installers = expected_asset_names(context.version)
    if draft is not None:
        remote_names = {
            str(asset.get("name") or "") for asset in draft.get("assets") or []
        }
        remote_names.discard("")
        allowed_before_manifest = expected_installers | {MANIFEST_NAME}
        if not expected_installers.issubset(remote_names):
            missing = sorted(expected_installers - remote_names)
            raise ReleaseError(
                "The draft is missing installers: " + ", ".join(missing)
            )
        unexpected = sorted(remote_names - allowed_before_manifest)
        if unexpected:
            raise ReleaseError(
                "The draft contains unexpected assets: " + ", ".join(unexpected)
            )

    if runner.dry_run:
        print("Would download and verify the four draft installers")
        print("Would upload SHA256SUMS.txt and publish", context.tag)
        return draft or {}

    if context.download_dir.exists():
        shutil.rmtree(context.download_dir)
    context.download_dir.mkdir(parents=True)
    runner.run(
        [
            "gh",
            "release",
            "download",
            context.tag,
            "--repo",
            context.repository,
            "--pattern",
            "CartoVox-*",
            "--dir",
            context.download_dir,
            "--clobber",
        ],
        mutating=True,
    )
    installers = release_assets(context.download_dir, version=context.version)
    require_matrix(installers, version=context.version, portable=True)
    manifest = write_manifest(context.download_dir, installers)
    verify_manifest(context.download_dir, installers)

    draft = ensure_remote_draft(context, runner)
    verify_remote_assets(
        draft,
        installers,
        expected_names=expected_installers,
    )
    upload_assets(context, runner, [manifest])
    complete_assets = [*installers, manifest]
    complete_names = expected_installers | {MANIFEST_NAME}
    complete = ensure_remote_draft(context, runner)
    verify_remote_assets(complete, complete_assets, expected_names=complete_names)

    title = f"CURRENT TESTER BUILD — CartoVox {context.tag}"
    runner.run(
        [
            "gh",
            "release",
            "edit",
            context.tag,
            "--repo",
            context.repository,
            "--draft=false",
            "--prerelease",
            "--title",
            title,
            "--notes-file",
            notes,
        ],
        mutating=True,
    )
    published = release_info(context, runner)
    if published is None or published.get("isDraft"):
        raise ReleaseError("GitHub did not publish the release")
    if not published.get("isPrerelease"):
        raise ReleaseError("Published release lost its pre-release label")
    verify_remote_assets(
        published,
        complete_assets,
        expected_names=complete_names,
    )

    if supersede_previous:
        resolved_previous = previous_tag
        if not resolved_previous:
            payload = _gh_json(
                runner,
                [
                    "gh",
                    "release",
                    "list",
                    "--repo",
                    context.repository,
                    "--limit",
                    "100",
                    "--json",
                    "tagName,name,isDraft,publishedAt",
                ],
            )
            resolved_previous = previous_release_tag(
                context.tag, payload if isinstance(payload, list) else []
            )
        if resolved_previous:
            runner.run(
                [
                    "gh",
                    "release",
                    "edit",
                    resolved_previous,
                    "--repo",
                    context.repository,
                    "--title",
                    f"SUPERSEDED — CartoVox {resolved_previous}",
                ],
                mutating=True,
            )

    context.asset_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(manifest, context.asset_dir / MANIFEST_NAME)
    state.status = "published"
    state.release_url = str(published.get("url") or "")
    write_release_state(context, state)
    return published


def print_status(context: ReleaseContext, runner: Runner) -> None:
    state = load_release_state(context)
    print(f"CartoVox {context.version} ({context.tag})")
    print(f"Repository: {context.repository}")
    print(f"Local state: {state.status if state else 'not started'}")
    local_names = {path.name for path in staged_installer_assets(context)}
    for name in sorted(expected_asset_names(context.version)):
        print(f"  {'ready' if name in local_names else 'missing':7} {name}")
    if runner.dry_run:
        return
    if shutil.which("gh") is None:
        print("Remote release: unavailable (GitHub CLI is not installed)")
        return
    try:
        require_gh(runner)
        info = release_info(context, runner)
    except ReleaseError as exc:
        print(f"Remote release: unavailable ({exc})")
        return
    if info is None:
        print("Remote release: absent")
        return
    remote_names = sorted(str(asset.get("name") or "") for asset in info.get("assets") or [])
    print(
        "Remote release:",
        "draft" if info.get("isDraft") else "published",
        str(info.get("url") or ""),
    )
    for name in remote_names:
        if name:
            print("  uploaded", name)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-version", default=APP_VERSION)
    parser.add_argument("--repo", default=PUBLIC_RELEASE_REPOSITORY)
    parser.add_argument("--dry-run", action="store_true")
    subparsers = parser.add_subparsers(dest="command", required=True)

    preflight = subparsers.add_parser("preflight", help="check tagged source state")
    preflight.add_argument("--require-main", action="store_true")
    preflight.add_argument("--require-synced", action="store_true")

    start = subparsers.add_parser("start", help="test and create or refresh a draft")
    start.add_argument("--skip-tests", action="store_true")

    build = subparsers.add_parser("build", help="build and stage this host platform")
    build.add_argument("--portable", action="store_true")
    build.add_argument("--skip-freeze", action="store_true")
    build.add_argument("--upload", action="store_true")

    stage = subparsers.add_parser("stage", help="copy existing installers into the release")
    stage.add_argument("assets", nargs="+", type=Path)
    stage.add_argument("--replace", action="store_true")
    stage.add_argument("--upload", action="store_true")

    subparsers.add_parser("upload", help="upload every locally staged installer")
    subparsers.add_parser("status", help="show local and GitHub release state")

    certify = subparsers.add_parser(
        "certify", help="account for every exact-candidate release gate"
    )
    certify.add_argument(
        "--allow-incomplete", action="store_true",
        help="write the truthful partial manifest without returning failure",
    )

    finalize = subparsers.add_parser(
        "finalize", help="verify, checksum, publish, and supersede the prior release"
    )
    finalize.add_argument("--previous-tag")
    finalize.add_argument("--no-supersede", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    context = release_context(args.release_version, args.repo)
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
            state = start_release(
                context,
                runner,
                skip_tests=args.skip_tests,
            )
            print(f"Release draft ready: {state.release_url or context.tag}")
        elif args.command == "build":
            staged = build_current_platform(
                context,
                runner,
                portable=args.portable,
                skip_freeze=args.skip_freeze,
                upload=args.upload,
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
            if args.upload:
                upload_assets(context, runner, staged or args.assets)
            for path in staged:
                print("Staged:", path)
        elif args.command == "upload":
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
            upload_assets(context, runner, staged_installer_assets(context))
        elif args.command == "status":
            print_status(context, runner)
        elif args.command == "certify":
            manifest = build_candidate_manifest(context.version, root=ROOT)
            output = candidate_manifest_path(ROOT, context.version)
            write_candidate_manifest(output, manifest)
            state = "COMPLETE" if manifest["complete"] else "INCOMPLETE"
            print(f"{state}: CartoVox {context.version} candidate evidence")
            for item in manifest["missing_or_failed"]:
                print(f"  - {item}")
            print("Manifest:", output)
            if not manifest["complete"] and not args.allow_incomplete:
                return 1
        elif args.command == "finalize":
            published = finalize_release(
                context,
                runner,
                previous_tag=args.previous_tag,
                supersede_previous=not args.no_supersede,
            )
            print("Published:", published.get("url") or context.tag)
        else:  # pragma: no cover - argparse enforces the command choices.
            raise ReleaseError(f"Unsupported command: {args.command}")
    except (ReleaseError, subprocess.CalledProcessError) as exc:
        print(f"release error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
