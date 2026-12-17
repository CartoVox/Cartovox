#!/usr/bin/env python3
"""Open the artifact this machine just built and check it as a product.

Every installer used to be verified by the hosted `Build desktop installers`
workflow. It installed what it had just produced, started it, opened a world
through the real routes, and took the application off the machine again. That
workflow was also the only caller of `desktop/build/smoke_frozen_app.py` for
the DMG, the Setup executable and the Debian package -- `build.py` and
`release_orchestrator.py` never called it -- so retiring the workflow did not
move those checks anywhere. It deleted them, and left a build path that
produced an installer nobody had opened.

So the checks come back to where the artifact is made, and `build.py
--installer` ends here. Each machine verifies its own artifact and only its
own: a Mac cannot install a `.deb`, and a verifier that pretends otherwise is
decoration. The Debian package is built and verified inside one Linux
container, as the hosted Linux runner did both on one runner; the portable
bundle is the one artifact whose freeze and verification cannot share a
container -- it is frozen on manylinux to hold its glibc baseline and has to
be started somewhere with a desktop userland -- so `build_linux_portable.sh`
calls this script itself for its second stage.

What each artifact has to prove, in the order it proves it:

  macOS    the app bundle's signature and the disk image both verify; the
           bundle still carries every web asset, font, licence document and
           provenance file; and, when this build was signed, the
           notarization ticket is stapled to the image. Then the frozen
           runtime passes the packaged smoke, its signature still verifies,
           and its world library is still there afterwards.
  Windows  the installer is installed silently into a scratch directory and
           the installed tree is checked the same way; the installed
           executable passes the packaged smoke; then the uninstaller runs
           and the library the smoke wrote has to survive it. That last one
           has a person behind it: removing CartoVox must not remove an
           author's worlds.
  Linux    the package's own metadata names this version and architecture;
           the extracted tree carries the pinned CPython, the assets and the
           menu entry; nothing of the system's graphics, font or C++ runtime
           stack was bundled from the build host; Qt's XCB plugin resolves
           every library it asks for; the binary passes the packaged smoke;
           and the application holds a window open under Xvfb instead of
           exiting on its own -- once on the software path, and once on the
           system's own OpenGL with no EGL, GLX or fontconfig failure.
  portable the same, plus the glibc and libstdc++ ceiling the bundle
           advertises and the runtime check it ships for its own users.

Nothing here is optional. A check whose tool is missing fails with the tool
named rather than quietly not running, because a verification that reports
success having skipped half of itself is worse than no verification at all.

Usage:
  python3 scripts/verify_installer.py [ARTIFACT] [--portable] [--app PATH]
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.build.build import (
    APP_DIST,
    BUILD_ROOT,
    INSTALLER_DIST,
    LINUX_PORTABLE_GLIBC,
    LINUX_PYTHON_VERSION,
    linux_architecture_tags,
    macos_architecture_tag,
    verify_frozen_licence_documents,
    verify_frozen_macos_floor,
    verify_macos_architecture,
    verify_frozen_qt_binding,
    _version_text,
    verify_frozen_linux_python,
    verify_frozen_linux_system_libraries,
    verify_frozen_transport_kernel,
    verify_frozen_web_assets,
    verify_update_licences,
)
from desktop.build.build_provenance import (
    BUILD_RECORD_FILENAME,
    SBOM_FILENAME,
    verify_build_provenance,
)
from desktop.build.release_evidence import (
    EvidenceError,
    file_sha256,
    source_snapshot,
)
from desktop.version import APP_DISPLAY_NAME, APP_VERSION, installer_stem


SMOKE = ROOT / "desktop" / "build" / "smoke_frozen_app.py"
VERIFY_LINUX_COMPAT = ROOT / "desktop" / "build" / "verify_linux_compat.py"
#: Wiped and re-created at the start of every verification, and deliberately
#: left behind afterwards: when a check fails, the half-installed tree it
#: failed on is the first thing worth looking at.
DEFAULT_SCRATCH = BUILD_ROOT / "verification"

#: The typefaces the dashboard loads and the licences they ship under. An
#: artifact that drops one renders in a substitute font on a machine with no
#: network to fetch the real one, which is every machine CartoVox runs on.
#: The CMYK output profile a Print (CMYK) atlas needs, and its licence.
BUNDLED_PROFILES = ("FOGRA39L_coated.icc", "LICENSE-FOGRA39L.txt")

BUNDLED_FONTS = (
    "NotoSansArabic-Variable.ttf",
    "OFL-NotoSansArabic.txt",
    "NotoSansDevanagari-Variable.ttf",
    "OFL-NotoSansDevanagari.txt",
    "NotoSansHebrew-Regular.ttf",
    "OFL-NotoSansHebrew.txt",
    "NotoSansThai-Variable.ttf",
    "OFL-NotoSansThai.txt",
    "NotoSansKhmer-Variable.ttf",
    "OFL-NotoSansKhmer.txt",
    "Archivo-Variable.ttf",
    "Archivo-Italic-Variable.ttf",
    "DMMono-Regular.ttf",
    "DMMono-Medium.ttf",
    "Newsreader-Variable.ttf",
    "Newsreader-Italic-Variable.ttf",
    "Cinzel-Variable.ttf",
    "CartoVoxFallbackSans.ttf",
    "CartoVoxFallbackSans.woff2",
    "CartoVoxFallbackSerif.ttf",
    "CartoVoxFallbackSerif.woff2",
    "LICENSE_DEJAVU.txt",
    "Archivo-Variable.woff2",
    "Archivo-Italic-Variable.woff2",
    "DMMono-Regular.woff2",
    "DMMono-Medium.woff2",
    "Newsreader-Variable.woff2",
    "Newsreader-Italic-Variable.woff2",
    "Cinzel-Variable.woff2",
    "Archivo-Variable-UI.woff2",
    "Archivo-Italic-Variable-UI.woff2",
    "DMMono-Regular-UI.woff2",
    "DMMono-Medium-UI.woff2",
    "Newsreader-Variable-UI.woff2",
    "Newsreader-Italic-Variable-UI.woff2",
    "Cinzel-Variable-UI.woff2",
    "OFL-Archivo.txt",
    "OFL-DMMono.txt",
    "OFL-Newsreader.txt",
    "OFL-Cinzel.txt",
    "AtkinsonHyperlegible-Regular.ttf",
    "AtkinsonHyperlegible-Regular.woff2",
    "AtkinsonHyperlegible-Italic.ttf",
    "AtkinsonHyperlegible-Italic.woff2",
    "AtkinsonHyperlegible-Bold.ttf",
    "AtkinsonHyperlegible-Bold.woff2",
    "AtkinsonHyperlegible-BoldItalic.ttf",
    "AtkinsonHyperlegible-BoldItalic.woff2",
    "OpenDyslexic-Regular.otf",
    "OpenDyslexic-Regular.woff2",
    "OpenDyslexic-Italic.otf",
    "OpenDyslexic-Italic.woff2",
    "OpenDyslexic-Bold.otf",
    "OpenDyslexic-Bold.woff2",
    "OpenDyslexic-BoldItalic.otf",
    "OpenDyslexic-BoldItalic.woff2",
    "OFL-AtkinsonHyperlegible.txt",
    "OFL-OpenDyslexic.txt",
)

#: Vendored libraries with no CDN fallback: the 3-D viewer and the Markdown
#: renderer simply stop existing if the installer leaves them out.
VENDORED_RUNTIME = (
    "vendor/three.min.js",
    "vendor/marked.min.js",
    "vendor/atlas-editor.min.js",
)

PROVENANCE_FILES = (BUILD_RECORD_FILENAME, SBOM_FILENAME)

#: How long the application has to keep a window open before the check is
#: satisfied, and the status `timeout` reports when it had to stop one that
#: was still up. A pass here is the run `timeout` had to interrupt.
STARTUP_SECONDS = 15
STARTUP_HELD_OPEN = 124

#: What the startup check asks Qt for on a host that cannot draw.
#:
#: This describes the harness, not the artifact. The check runs under Xvfb --
#: there is no GPU and no compositor by construction -- and on a machine with
#: no working GL at all, Qt aborts in the renderer before it has said anything
#: about whether the bundle is intact. That is the harness failing, not the
#: application.
#:
#: It was the portable bundle's alone because a hosted runner happened to
#: carry enough of mesa for the package check to survive without it. A build
#: container does not, and neither does a headless build machine, so both
#: Linux artifacts ask for the software path now.
#:
#: This does not soften the check. What it proves is that the application
#: keeps a window open instead of exiting, which is what catches a broken
#: platform plugin; that the runtime genuinely serves and works is proven
#: separately, and harder, by the packaged smoke driving it over HTTP.
HEADLESS_STARTUP_ENVIRONMENT = {
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "QT_QUICK_BACKEND": "software",
    "QT_XCB_GL_INTEGRATION": "none",
    "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu",
}

#: The second startup asks for nothing: Qt and Chromium take the system's
#: own OpenGL and EGL, as they do on a tester's desktop. Under Xvfb that is
#: Mesa's llvmpipe, which every verification container installs.
#:
#: The software-only check above was the only one for four releases, so the
#: GL path was never started anywhere before a tester did -- and Delta V7's
#: bundled libstdc++ stopped the system's Mesa loading at all. Holding the
#: window open is not enough on its own here: Chromium falls back to
#: software and keeps the window up while its GPU process has failed, so the
#: output is read for the messages each layer prints when it cannot.
SYSTEM_GRAPHICS_ENVIRONMENT = {
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
}
SYSTEM_GRAPHICS_FAILURES = (
    "Could not initialize GLX",
    "EGL not available",
    "Failed to get system egl display",
    "Initialization of all EGL display types failed",
    "GLOzone not found",
    "Fontconfig error",
    "version `GLIBCXX_",
)


class VerificationError(RuntimeError):
    """A built artifact failed a check a user would otherwise have hit."""


@dataclass
class Report:
    """What was verified, in the order it was verified."""

    artifact: Path
    kind: str
    checks: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    commands: list[list[str]] = field(default_factory=list)
    build_record: dict | None = None

    def passed(self, check: str) -> None:
        self.checks.append(check)
        print(f"  ok   {check}", flush=True)

    def note(self, text: str) -> None:
        self.notes.append(text)
        print(f"  --   {text}", flush=True)


def run(
    report: Report,
    command: list,
    *,
    cwd: Path = ROOT,
    capture: bool = False,
    check: bool = True,
    extra_env: dict[str, str] | None = None,
    log: Path | None = None,
) -> subprocess.CompletedProcess:
    """Run one external command, recording it on the report.

    ``log`` sends its output to a file rather than a pipe: an application
    ``timeout`` stopped can leave children holding a pipe open, and a pipe
    nobody reads until they exit would hang the verification.
    """
    words = [str(part) for part in command]
    report.commands.append(words)
    print("  +    " + " ".join(words), flush=True)
    environment = None
    if extra_env:
        environment = os.environ.copy()
        environment.update(extra_env)
    if log is not None:
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w", encoding="utf-8") as output:
            return _checked(words, subprocess.run(
                words,
                cwd=cwd,
                env=environment,
                stdout=output,
                stderr=subprocess.STDOUT,
                check=False,
            ), check=check, capture=False)
    result = subprocess.run(
        words,
        cwd=cwd,
        env=environment,
        capture_output=capture,
        text=capture,
        check=False,
    )
    return _checked(words, result, check=check, capture=capture)


def _checked(
    words: list[str],
    result: subprocess.CompletedProcess,
    *,
    check: bool,
    capture: bool,
) -> subprocess.CompletedProcess:
    if check and result.returncode != 0:
        detail = ""
        if capture and getattr(result, "stderr", None):
            detail = f"\n{result.stderr.strip()}"
        raise VerificationError(
            f"{words[0]} failed with status {result.returncode}: "
            f"{' '.join(words)}{detail}"
        )
    return result


def require_tools(*names: str) -> None:
    """Refuse to start a verification this machine cannot finish."""
    missing = [name for name in names if shutil.which(name) is None]
    if missing:
        raise VerificationError(
            "This machine cannot verify what it built: "
            + ", ".join(missing)
            + " not found on PATH. Install them and verify again. A check "
            "that cannot run is a check that did not run, and an artifact "
            "nobody opened is not a verified artifact."
        )


def default_artifact(portable: bool = False) -> Path:
    """The installer this platform's build has just written."""
    if portable:
        architecture, _package = linux_architecture_tags()
        return INSTALLER_DIST / (
            f"{installer_stem()}-Linux-{architecture}-"
            f"glibc{LINUX_PORTABLE_GLIBC}-portable.tar.gz"
        )
    if sys.platform == "darwin":
        return INSTALLER_DIST / (
            f"{installer_stem()}-macOS-{macos_architecture_tag()}.dmg"
        )
    if sys.platform.startswith("win"):
        return INSTALLER_DIST / f"{installer_stem()}-Windows-Setup.exe"
    if sys.platform.startswith("linux"):
        architecture, _package = linux_architecture_tags()
        return INSTALLER_DIST / f"{installer_stem()}-Linux-{architecture}.deb"
    raise VerificationError(f"No CartoVox installer is built on {sys.platform}")


def verification_report_path(artifact: Path) -> Path:
    """Keep an artifact's machine-verification evidence beside the build."""
    artifact = Path(artifact)
    return artifact.with_name(f"{artifact.name}.verification.json")


def write_verification_report(
    report: Report,
    destination: Path,
    *,
    source: dict | None = None,
) -> Path:
    """Persist a passing native verification as exact-candidate evidence."""
    if report.build_record is None:
        raise VerificationError(
            "The installed artifact did not expose a verified build record"
        )
    artifact = Path(report.artifact)
    if source is None:
        try:
            source = source_snapshot(ROOT)
        except EvidenceError:
            build_source = report.build_record.get("source") or {}
            if not all(build_source.get(key) not in {None, "", "unknown"}
                       for key in ("commit", "tree", "dirty")):
                raise VerificationError(
                    "Neither the verification checkout nor the installed "
                    "build record identifies an exact source tree"
                )
            source = {
                "commit": build_source["commit"],
                "tree": build_source["tree"],
                "branch": "",
                "dirty": build_source["dirty"],
                "changes": [],
                "upstream": None,
                "upstream_commit": None,
                "tag": None,
                "tag_commit": None,
                "tag_object_type": None,
            }
    payload = {
        "schema_version": 1,
        "kind": "cartovox-artifact-verification",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "passed": True,
        "source": source,
        "artifact": {
            "name": artifact.name,
            "bytes": artifact.stat().st_size,
            "sha256": file_sha256(artifact),
        },
        "verification_host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "python_implementation": platform.python_implementation(),
        },
        "verification": {
            "kind": report.kind,
            "checks": report.checks,
            "notes": report.notes,
            "commands": report.commands,
        },
        "build_record": report.build_record,
    }
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(destination)
    return destination


@contextmanager
def _as_verification_failure():
    """Report a shared build check's refusal as this script's own failure.

    `build.py` raises plain ``RuntimeError`` because it is checking a tree it
    just wrote. Here the same functions are checking an installed copy, and a
    caller catching one kind of failure should catch all of them.
    """
    try:
        yield
    except VerificationError:
        raise
    except RuntimeError as error:
        raise VerificationError(str(error)) from error


@contextmanager
def scratch_directory(scratch: Path | None):
    """An empty directory to install into, and the marker that it is ours.

    Verifying starts by emptying this, so it will only ever empty a directory
    a previous verification left behind. `--scratch ~/Desktop` is a mistake
    somebody will make exactly once, and it must not cost them their desktop.
    """
    directory = Path(scratch) if scratch is not None else DEFAULT_SCRATCH
    marker = directory / ".cartovox-verification"
    if directory.exists():
        if not marker.is_file():
            raise VerificationError(
                f"{directory} holds something other than a previous "
                "verification, so it will not be emptied. Point --scratch at "
                "a new or disposable directory."
            )
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    marker.write_text(
        f"Scratch space for verifying CartoVox {APP_VERSION}. Deleted and "
        "recreated by every run of scripts/verify_installer.py.\n",
        encoding="utf-8",
    )
    yield directory


# ---------------------------------------------------------------------------
# Checks shared by every artifact
# ---------------------------------------------------------------------------


def verify_payload(report: Report, output: Path) -> Path:
    """Everything an installed or extracted tree still has to carry.

    ``output`` is the installed application the way a user would start it: the
    ``.app`` bundle on macOS, the executable inside the installation directory
    everywhere else. Both layouts are the ones `build.py` already knows how to
    read, so the checks that guard the frozen build guard the installed copy
    of it too -- which is the copy that can lose files to a packaging step.

    The named files come first and the exhaustive comparison last, so the
    message a person reads names the font or the viewer they are missing
    rather than one line of a diff over the whole dashboard.
    """
    with _as_verification_failure():
        internal = verify_frozen_licence_documents(output)
        verify_update_licences(output)
    report.passed("the licence and third-party notices are installed unchanged")
    report.passed("cryptography's dist-info contains the Apache and BSD licences")

    payload_platform = (
        "darwin" if output.suffix.lower() == ".app"
        else "win32" if output.suffix.lower() == ".exe"
        else "linux"
    )
    with _as_verification_failure():
        verify_frozen_qt_binding(output, payload_platform)
    report.passed("the installed desktop binding matches the platform policy")

    bundled_web = internal / "web"
    fonts = bundled_web / "vendor" / "fonts"
    missing = [name for name in BUNDLED_FONTS if not (fonts / name).is_file()]
    if missing:
        raise VerificationError(
            "The installed tree is missing bundled fonts: " + ", ".join(missing)
        )
    report.passed(f"all {len(BUNDLED_FONTS)} bundled font assets are installed")

    profiles = internal / "assets" / "icc"
    missing = [name for name in BUNDLED_PROFILES if not (profiles / name).is_file()]
    if missing:
        raise VerificationError(
            "The installed tree is missing the print colour profile: " + ", ".join(missing)
        )
    report.passed("the print colour profile and its licence are installed")

    missing = [
        relative
        for relative in VENDORED_RUNTIME
        if not (bundled_web / relative).is_file()
    ]
    if missing:
        raise VerificationError(
            "The installed tree is missing vendored runtime files: "
            + ", ".join(missing)
        )
    report.passed("the vendored viewer and Markdown runtime are installed")

    provenance = internal / "build-provenance"
    missing = [
        name for name in PROVENANCE_FILES if not (provenance / name).is_file()
    ]
    if missing:
        raise VerificationError(
            f"The installed tree is missing {', '.join(missing)} under "
            f"{provenance}"
        )
    with _as_verification_failure():
        verified_provenance = verify_build_provenance(provenance)
    report.build_record = verified_provenance["record"]
    report.passed("the build record and its SBOM are installed and agree")

    kernel_record = report.build_record.get("transport_kernel")
    with _as_verification_failure():
        kernel = verify_frozen_transport_kernel(output, kernel_record)
    if kernel is None:
        report.note("this build carries no moisture transport kernel "
                    f"({kernel_record.get('reason')}); its worlds build on the "
                    "slower NumPy path")
    else:
        report.passed("the installed runtime carries the moisture transport kernel "
                      "its build record names, checked split over "
                      f"{kernel_record['threads_checked']} threads against one; "
                      "the packaged smoke proves it loads threaded")

    with _as_verification_failure():
        verify_frozen_web_assets(output)
    report.passed("the interface is sealed and matches the checkout; nothing readable is loose")
    return internal


def run_packaged_smoke(
    report: Report, executable: Path, *, keep_data: Path | None = None
) -> None:
    """Start the installed runtime and open a world through the real routes."""
    command: list = [sys.executable, SMOKE, "--executable", executable]
    if keep_data is not None:
        command += ["--keep-data", keep_data]
    run(report, command)
    report.passed("the installed runtime passed the packaged smoke")


def require_library_survived(report: Report, keep_data: Path, what: str) -> Path:
    """The world the smoke wrote is still on disk after ``what`` happened."""
    survivors = sorted(Path(keep_data).rglob("world.json"))
    if not survivors:
        raise VerificationError(
            f"{what} removed the world library the packaged smoke wrote under "
            f"{keep_data}. An author's worlds must outlive the application."
        )
    report.passed(f"the world library survived {what.lower()}")
    return survivors[0]


def verify_graphical_startup(
    report: Report,
    executable: Path,
    data_root: Path,
    *,
    label: str,
    extra_env: dict[str, str] | None = None,
    log: Path | None = None,
    refuse: tuple[str, ...] = (),
) -> None:
    """The application keeps a window open rather than closing itself.

    A frozen Qt application with a broken platform plugin exits in a second
    with a status nobody looks at. The pass condition is therefore inverted:
    the run that succeeds is the one ``timeout`` has to interrupt.

    With ``log``, the output is kept there and any line containing one of
    ``refuse`` fails the check even though the window stayed open.
    """
    require_tools("timeout", "xvfb-run")
    environment = {"CARTOVOX_DATA_DIR": str(data_root)}
    environment.update(extra_env or {})
    # xvfb-run's default screen is 8 bits deep, which no GL configuration
    # matches; a 24-bit screen is what a desktop has.
    result = run(
        report,
        [
            "timeout",
            "--signal=TERM",
            "--kill-after=5s",
            f"{STARTUP_SECONDS}s",
            "xvfb-run",
            "-a",
            "-s",
            "-screen 0 1280x800x24",
            executable,
        ],
        check=False,
        extra_env=environment,
        log=log,
    )
    if result.returncode != STARTUP_HELD_OPEN:
        raise VerificationError(
            f"{label} exited before its window had stayed open (status "
            f"{result.returncode}). A passing startup is the one timeout had "
            f"to stop after {STARTUP_SECONDS}s."
            + (f" Its output is in {log}." if log is not None else "")
        )
    if log is not None and refuse:
        text = Path(log).read_text(encoding="utf-8", errors="replace") if Path(log).is_file() else ""
        failures = sorted({
            line.strip() for line in text.splitlines()
            if any(marker in line for marker in refuse)
        })
        if failures:
            raise VerificationError(
                f"{label} held its window open, but its graphics or font stack "
                f"failed on this system (full output in {log}):\n  "
                + "\n  ".join(failures[:12])
            )
    report.passed(f"{label} held its window open under Xvfb")


# ---------------------------------------------------------------------------
# macOS
# ---------------------------------------------------------------------------


def verify_macos(installer: Path, *, app: Path | None, scratch: Path) -> Report:
    require_tools("codesign", "hdiutil")
    report = Report(installer, "macOS disk image")
    app = Path(app) if app is not None else APP_DIST / f"{APP_DISPLAY_NAME}.app"
    if not app.is_dir():
        raise VerificationError(f"There is no application bundle to verify: {app}")

    run(report, ["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])
    report.passed("the application bundle's signature verifies")
    run(report, ["hdiutil", "verify", installer])
    report.passed("the disk image verifies")

    verify_payload(report, app)

    with _as_verification_failure():
        tag = installer.stem.rsplit("-", 1)[-1]
        if tag not in {"arm64", "x64"}:
            raise VerificationError(f"Unknown macOS installer architecture: {installer.name}")
        verify_macos_architecture(app, tag)
        highest = verify_frozen_macos_floor(app)
    report.passed(
        "the declared macOS floor covers every bundled library (the highest "
        f"needs macOS {_version_text(highest)})")

    # The hosted job notarized and stapled only when a signing certificate was
    # configured, and validated the ticket in the same step. The same env var
    # `build.py` signs with decides it here, so a signed build that never made
    # it past Apple is refused and an unsigned technical alpha says so out loud
    # rather than appearing to have been checked.
    if os.environ.get("ATLAS_MACOS_CODESIGN_IDENTITY", "").strip():
        run(report, ["xcrun", "stapler", "validate", installer])
        report.passed("the notarization ticket is stapled to the disk image")
    else:
        report.note(
            "unsigned technical-alpha build: there is no notarization ticket "
            "to staple or validate"
        )

    keep_data = scratch / "smoke-keep"
    run_packaged_smoke(
        report, app / "Contents" / "MacOS" / APP_DISPLAY_NAME, keep_data=keep_data
    )
    require_library_survived(report, keep_data, "Shutting the application down")
    run(report, ["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])
    report.passed("the application's signature still verifies after packaged startup")
    return report


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------


def verify_windows(installer: Path, *, scratch: Path) -> Report:
    require_tools("powershell")
    report = Report(installer, "Windows installer")

    thumbprint = os.environ.get("ATLAS_WINDOWS_CERT_THUMBPRINT", "").strip()
    if thumbprint:
        from desktop.build.signing import verify_windows_signature
        with _as_verification_failure():
            verify_windows_signature(installer, thumbprint,
                                     run=lambda command: run(report, command))
        report.passed("the installer carries the expected valid timestamped Authenticode signature")
    else:
        report.note(
            "unsigned technical-alpha build: there is no Authenticode "
            "signature to validate"
        )

    install_dir = scratch / "atlas-install-check"
    if " " in str(install_dir):
        raise VerificationError(
            f"NSIS takes /D= as the unquoted rest of the command line, so the "
            f"test installation cannot go somewhere with a space in its path: "
            f"{install_dir}. Pass --scratch a path without one."
        )
    run(report, [installer, "/S", f"/D={install_dir}"])
    executable = install_dir / f"{APP_DISPLAY_NAME}.exe"
    if not executable.is_file():
        raise VerificationError(
            f"A silent install produced no {executable.name} under {install_dir}"
        )
    report.passed("a silent install produced a complete installation")

    verify_payload(report, executable)

    keep_data = scratch / "smoke-keep"
    run_packaged_smoke(report, executable, keep_data=keep_data)

    uninstaller = install_dir / f"Uninstall {APP_DISPLAY_NAME}.exe"
    if not uninstaller.is_file():
        raise VerificationError(f"The installation carries no {uninstaller.name}")
    run(report, [uninstaller, "/S"])
    report.passed("the uninstaller removed the installation")
    require_library_survived(report, keep_data, "Uninstalling CartoVox")
    return report


# ---------------------------------------------------------------------------
# Linux: Debian package
# ---------------------------------------------------------------------------


def verify_system_libraries_left_out(report: Report, executable: Path) -> None:
    """No copy of the system's graphics, font or C++ runtime stack shipped.

    Delta V7 carried AlmaLinux 8's libstdc++, libgbm and fontconfig, which
    stopped a current desktop's Mesa loading at all; the list and its reasons
    are in desktop/build/linux_system_libraries.py.
    """
    with _as_verification_failure():
        verify_frozen_linux_system_libraries(executable)
    report.passed(
        "the graphics, font, C++ runtime and session libraries come from "
        "the system, not the build host"
    )


def verify_linux_package(installer: Path, *, scratch: Path) -> Report:
    require_tools("dpkg-deb", "desktop-file-validate", "ldd", "timeout", "xvfb-run")
    report = Report(installer, "Debian package")
    _release_arch, package_arch = linux_architecture_tags()

    for field_name, expected in (
        ("Package", "cartovox"),
        ("Version", APP_VERSION),
        ("Architecture", package_arch),
    ):
        actual = run(
            report,
            ["dpkg-deb", "--field", installer, field_name],
            capture=True,
        ).stdout.strip()
        if actual != expected:
            raise VerificationError(
                f"The package declares {field_name} {actual!r}, not {expected!r}"
            )
    report.passed(
        f"the package declares cartovox {APP_VERSION} for {package_arch}"
    )

    extracted = scratch / "package"
    run(report, ["dpkg-deb", "--extract", installer, extracted])
    payload = extracted / "opt" / "cartovox"
    executable = payload / APP_DISPLAY_NAME
    launcher = extracted / "usr" / "bin" / "cartovox"
    for path in (executable, launcher):
        if not path.is_file() or not os.access(path, os.X_OK):
            raise VerificationError(
                f"The installed tree has no executable at {path}"
            )
    report.passed("the package installs both the application and its launcher")

    with _as_verification_failure():
        runtime = verify_frozen_linux_python(executable)
    expected_runtime = (
        f"libpython{LINUX_PYTHON_VERSION[0]}.{LINUX_PYTHON_VERSION[1]}.so.1.0"
    )
    if runtime.name != expected_runtime:
        raise VerificationError(
            f"The package ships {runtime.name}, not the pinned "
            f"{expected_runtime}"
        )
    report.passed(f"the package ships the pinned {expected_runtime}")
    verify_system_libraries_left_out(report, executable)

    verify_payload(report, executable)

    run(
        report,
        [
            "desktop-file-validate",
            extracted / "usr" / "share" / "applications" / "cartovox.desktop",
        ],
    )
    report.passed("the Applications-menu entry is valid")

    plugins = sorted(payload.rglob("platforms/libqxcb.so"))
    if not plugins:
        raise VerificationError(
            "Qt's XCB platform plugin is not in the package; the application "
            "cannot open a window without it"
        )
    listing = run(report, ["ldd", plugins[0]], capture=True).stdout
    unresolved = [
        line.strip() for line in listing.splitlines() if "not found" in line
    ]
    if unresolved:
        raise VerificationError(
            "Qt's XCB platform plugin cannot resolve every library it needs, "
            "so the application will not start on a clean desktop:\n  "
            + "\n  ".join(unresolved)
        )
    report.passed("Qt's XCB platform plugin resolves every library it needs")

    run_packaged_smoke(report, executable)
    verify_graphical_startup(
        report,
        executable,
        scratch / "startup",
        label="The installed application",
        extra_env=HEADLESS_STARTUP_ENVIRONMENT,
    )
    verify_graphical_startup(
        report,
        executable,
        scratch / "startup-system-graphics",
        label="The installed application, on the system's OpenGL,",
        extra_env=SYSTEM_GRAPHICS_ENVIRONMENT,
        log=scratch / "startup-system-graphics.log",
        refuse=SYSTEM_GRAPHICS_FAILURES,
    )
    return report


# ---------------------------------------------------------------------------
# Linux: portable compatibility bundle
# ---------------------------------------------------------------------------


def verify_linux_portable(archive: Path, *, scratch: Path) -> Report:
    require_tools("tar", "timeout", "xvfb-run")
    report = Report(archive, "portable Linux bundle")

    extracted = scratch / "portable"
    extracted.mkdir(parents=True, exist_ok=True)
    run(report, ["tar", "-xzf", archive, "-C", extracted])
    bundles = sorted(path for path in extracted.iterdir() if path.is_dir())
    if len(bundles) != 1:
        raise VerificationError(
            f"The portable archive unpacked to {len(bundles)} directories; "
            "it must unpack to exactly one named bundle"
        )
    bundle = bundles[0]

    launcher = bundle / "run-cartovox"
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise VerificationError(f"The bundle has no executable {launcher.name}")
    report.passed("the archive unpacked to one bundle with its launcher")

    # The glibc ceiling is checked against what shipped, not against the build
    # tree it came from: the archive is the thing a Fedora or Arch desktop unpacks.
    run(
        report,
        [
            sys.executable,
            VERIFY_LINUX_COMPAT,
            bundle / APP_DISPLAY_NAME,
            "--max-glibc",
            LINUX_PORTABLE_GLIBC,
        ],
    )
    report.passed(
        f"nothing in the bundle needs glibc newer than {LINUX_PORTABLE_GLIBC}"
        " or a libstdc++ newer than GCC 11's"
    )
    verify_system_libraries_left_out(
        report, bundle / APP_DISPLAY_NAME / APP_DISPLAY_NAME)

    run(report, [bundle / "check-runtime.sh"])
    report.passed("the bundle's own runtime check passes on this host")

    executable = bundle / APP_DISPLAY_NAME / APP_DISPLAY_NAME
    verify_payload(report, executable)
    run_packaged_smoke(report, executable)
    verify_graphical_startup(
        report,
        launcher,
        scratch / "startup",
        label="The portable application",
        extra_env=HEADLESS_STARTUP_ENVIRONMENT,
    )
    verify_graphical_startup(
        report,
        launcher,
        scratch / "startup-system-graphics",
        label="The portable application, on the system's OpenGL,",
        extra_env=SYSTEM_GRAPHICS_ENVIRONMENT,
        log=scratch / "startup-system-graphics.log",
        refuse=SYSTEM_GRAPHICS_FAILURES,
    )
    return report


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


def verify_linux_appimage(image: Path, *, scratch: Path) -> Report:
    """Inspect the shipped filesystem and open a world through the single-file runtime."""
    from desktop.build.linux_appimage import runtime_command
    from desktop.build.smoke_frozen_app import make_data_root, verify_transport_kernel_loaded
    image = image.resolve()
    if not os.access(image, os.X_OK):
        raise VerificationError(f"The AppImage lacks its executable bit: {image}")
    with image.open("rb") as stream:
        header = stream.read(20)
    if (header[:6] != b"\x7fELF\x02\x01" or header[8:11] != b"AI\x02"
            or header[18:20] != b"\x3e\x00"):
        raise VerificationError("Expected a type-2 x86-64 AppImage")
    report = Report(image, "Linux AppImage")
    command = runtime_command(image)
    run(report, [*command, "--appimage-extract"], cwd=scratch, log=scratch / "extract.log")
    appdir = scratch / "squashfs-root"
    executable = appdir / "usr/lib/cartovox" / APP_DISPLAY_NAME
    if (not executable.is_file() or (appdir / "AppRun").resolve() != executable
            or not (appdir / "cartovox.desktop").is_file() or not (appdir / "cartovox.png").is_file()):
        raise VerificationError("The AppImage lacks its application entry point, desktop file or icon")
    run(report, [sys.executable, VERIFY_LINUX_COMPAT, executable.parent, "--max-glibc", LINUX_PORTABLE_GLIBC])
    verify_system_libraries_left_out(report, executable)
    verify_payload(report, executable)
    # No FUSE device or privileged container is needed. Drive this very file,
    # including its runtime and argument forwarding, through the packaged smoke.
    launcher = scratch / "launch-appimage"
    launcher.write_text("#!/bin/sh\nexec " + shlex.join([str(x) for x in command])
                        + ' --appimage-extract-and-run "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    smoke_data = scratch / "smoke"
    run(report, [sys.executable, SMOKE, "--executable", launcher, "--timeout", "120",
                 "--keep-data", smoke_data])
    verify_transport_kernel_loaded(executable, make_data_root(smoke_data) / "logs")
    report.passed("the single-file runtime opened the packaged smoke world and served its exports")
    verify_graphical_startup(report, appdir / "AppRun", scratch / "desktop",
                             label="The AppImage desktop", extra_env=HEADLESS_STARTUP_ENVIRONMENT)
    return report


def verify_installer(
    artifact: Path | None = None,
    *,
    app: Path | None = None,
    portable: bool = False,
    scratch: Path | None = None,
    report_path: Path | None = None,
) -> Report:
    """Verify one built artifact on the platform that built it."""
    artifact = Path(artifact) if artifact is not None else default_artifact(portable)
    if not artifact.is_file():
        raise VerificationError(f"There is no artifact to verify: {artifact}")

    if report_path is not None:
        Path(report_path).unlink(missing_ok=True)

    with scratch_directory(scratch) as workspace:
        if artifact.suffix == ".AppImage":
            if sys.platform != "linux":
                raise VerificationError("Verify the Linux AppImage on Linux")
            report = verify_linux_appimage(artifact, scratch=workspace)
        elif portable:
            if not sys.platform.startswith("linux"):
                raise VerificationError(
                    "The portable Linux bundle is verified on Linux; "
                    "scripts/build_linux_portable.sh runs a container for it"
                )
            report = verify_linux_portable(artifact, scratch=workspace)
        elif sys.platform == "darwin":
            report = verify_macos(artifact, app=app, scratch=workspace)
        elif sys.platform.startswith("win"):
            report = verify_windows(artifact, scratch=workspace)
        elif sys.platform.startswith("linux"):
            report = verify_linux_package(artifact, scratch=workspace)
        else:
            raise VerificationError(
                f"CartoVox builds no installer on {sys.platform}, so there is "
                "nothing here to verify"
            )
    if report_path is not None:
        write_verification_report(report, report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "artifact", nargs="?", type=Path,
        help="the installer to verify (default: the one this platform builds)",
    )
    parser.add_argument(
        "--portable", action="store_true",
        help="verify the portable Linux compatibility bundle",
    )
    parser.add_argument(
        "--app", type=Path,
        help="the macOS application bundle the disk image was built from",
    )
    parser.add_argument(
        "--scratch", type=Path, default=None,
        help=f"where to install and unpack while checking (default: "
             f"{DEFAULT_SCRATCH.relative_to(ROOT)})",
    )
    parser.add_argument(
        "--report", type=Path,
        help=("write exact-source JSON evidence (default: beside the "
              "verified artifact)"),
    )
    args = parser.parse_args(argv)

    artifact = args.artifact or default_artifact(args.portable)
    report_path = args.report or verification_report_path(artifact)
    print(f"Verifying {artifact.name}", flush=True)
    try:
        report = verify_installer(
            artifact,
            app=args.app,
            portable=args.portable,
            scratch=args.scratch,
            report_path=report_path,
        )
    except VerificationError as failure:
        print(f"\nFAILED  {artifact.name}\n  {failure}", flush=True)
        return 1
    print(
        f"\n{report.artifact.name}: {len(report.checks)} checks passed on this "
        f"{report.kind} after {len(report.commands)} commands",
        flush=True,
    )
    print(f"Evidence: {report_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
