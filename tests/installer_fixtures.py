"""A stand-in for the machine that installs what a build has just produced.

`scripts/verify_installer.py` is the check the deleted desktop workflow used
to be: it installs the artifact, reads the installed tree, starts the
application, and takes it off the machine again. None of that can happen in
the suite -- there is no DMG, no NSIS and no dpkg on the machine running
these tests, and three of the four artifacts are for other operating systems
entirely.

So the suite fakes the *machine*, never the checks. ``FakeShell`` answers
every external command a verification runs, and when it answers it does to
the filesystem what the real command would have done: an extraction leaves a
tree behind, a silent install leaves an installation, the packaged smoke
leaves a world library, an uninstaller takes the installation away. The
verification then runs for real against that, so what a test reads back is
what it genuinely looked for and genuinely refused -- not what its source
appears to say.

Each fake installation carries the real `web/` tree and the real licence
documents, because that is what the byte-for-byte checks compare against; a
test that wants to prove a check bites deletes one file from it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import shutil
import subprocess

from desktop.build.build import linux_architecture_tags
from desktop.build.build_provenance import write_build_provenance
from desktop.version import APP_DISPLAY_NAME, APP_VERSION, installer_stem


ROOT = Path(__file__).resolve().parents[1]
#: The Debian architecture a build on *this* machine would declare. Pinning
#: amd64 here would only prove the suite agrees with itself on an x86 host.
_RELEASE_ARCH, _PACKAGE_ARCH = linux_architecture_tags()

#: What each platform's build writes into `desktop/dist/installers`.
ARTIFACT_NAMES = {
    "macos": f"{installer_stem()}-macOS-arm64.dmg",
    "windows": f"{installer_stem()}-Windows-Setup.exe",
    "linux": f"{installer_stem()}-Linux-{_RELEASE_ARCH}.deb",
    "portable": (
        f"{installer_stem()}-Linux-{_RELEASE_ARCH}-glibc2.34-portable.tar.gz"
    ),
}
PORTABLE_BUNDLE_NAME = ARTIFACT_NAMES["portable"].removesuffix(".tar.gz")
PINNED_LINUX_RUNTIME = "libpython3.14.so.1.0"


def bundled_payload(internal: Path, *, linux_qt: bool = False) -> Path:
    """Everything an installed tree carries beside the executable."""
    internal.mkdir(parents=True, exist_ok=True)
    # The interface ships sealed; only the third-party vendor folder is loose.
    from desktop.build.web_pack import build_pack
    build_pack(ROOT / "web", internal / "web.pack")
    shutil.copytree(ROOT / "web" / "vendor", internal / "web" / "vendor", dirs_exist_ok=True)
    shutil.copytree(ROOT / "assets" / "icc", internal / "assets" / "icc", dirs_exist_ok=True)
    for name in ("LICENSE", "LICENSE-ASSETS.md", "TRADEMARKS.md", "THIRD-PARTY-NOTICES.md"):
        shutil.copy2(ROOT / name, internal / name)
    crypto = internal / "cryptography-50.0.2.dist-info"
    licences = crypto / "licenses"
    licences.mkdir(parents=True)
    (crypto / "METADATA").write_text("Name: cryptography\nVersion: 50.0.2\n")
    (licences / "LICENSE.APACHE").write_text("Fixture Apache licence\n")
    (licences / "LICENSE.BSD").write_text("Fixture BSD licence\n")
    if linux_qt:
        (internal / "PySide6").mkdir()
        shutil.copytree(
            ROOT / "desktop" / "legal" / "qt",
            internal / "third-party-licenses" / "qt",
        )
    write_build_provenance(internal / "build-provenance")
    return internal


def one_folder_installation(
    directory: Path, executable_name: str, *, linux_qt: bool = False
) -> Path:
    """The layout PyInstaller writes and both installers copy."""
    directory.mkdir(parents=True, exist_ok=True)
    executable = directory / executable_name
    executable.write_bytes(b"frozen application")
    executable.chmod(0o755)
    bundled_payload(directory / "_internal", linux_qt=linux_qt)
    return executable


def macos_application(directory: Path) -> Path:
    """The `.app` the disk image is built around."""
    app = directory / f"{APP_DISPLAY_NAME}.app"
    binary = app / "Contents" / "MacOS" / APP_DISPLAY_NAME
    binary.parent.mkdir(parents=True, exist_ok=True)
    import struct
    binary.write_bytes(struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 0, 0, 0, 0))
    binary.chmod(0o755)
    bundled_payload(app / "Contents" / "Resources")
    # The stub executable has no minimum-version load command.
    import plistlib
    from desktop.version import MACOS_MINIMUM_VERSION
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": APP_DISPLAY_NAME,
        "LSMinimumSystemVersion": MACOS_MINIMUM_VERSION}))
    return app


def debian_tree(destination: Path) -> Path:
    """What `dpkg-deb --extract` leaves behind."""
    payload = destination / "opt" / "cartovox"
    executable = one_folder_installation(
        payload, APP_DISPLAY_NAME, linux_qt=True
    )
    internal = payload / "_internal"
    (internal / PINNED_LINUX_RUNTIME).write_bytes(b"cpython")
    platforms = internal / "PySide6" / "Qt" / "plugins" / "platforms"
    platforms.mkdir(parents=True, exist_ok=True)
    (platforms / "libqxcb.so").write_bytes(b"qt platform plugin")

    launcher = destination / "usr" / "bin" / "cartovox"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text("#!/bin/sh\nexec /opt/cartovox/CartoVox \"$@\"\n")
    launcher.chmod(0o755)

    entry = destination / "usr" / "share" / "applications" / "cartovox.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("[Desktop Entry]\nName=CartoVox\nType=Application\n")
    return executable


def portable_bundle(destination: Path, name: str = PORTABLE_BUNDLE_NAME) -> Path:
    """What unpacking the portable archive leaves behind."""
    bundle = destination / name
    one_folder_installation(
        bundle / APP_DISPLAY_NAME, APP_DISPLAY_NAME, linux_qt=True
    )
    for script in ("run-cartovox", "check-runtime.sh"):
        path = bundle / script
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
    (bundle / "README.txt").write_text("Portable CartoVox\n")
    return bundle


def smoke_library(keep_data: Path) -> Path:
    """The world library `smoke_frozen_app.py --keep-data` leaves on disk."""
    world = keep_data / "CartoVox Stüdio" / "worlds" / "world_professionalization"
    world.mkdir(parents=True, exist_ok=True)
    for name in ("world.json", "world_data.npz", "world_summary.json"):
        (world / name).write_bytes(b"world")
    return world


@dataclass
class FakeShell:
    """Every external command a verification runs, and what it leaves behind."""

    package_fields: dict[str, str] = field(
        default_factory=lambda: {
            "Package": "cartovox",
            "Version": APP_VERSION,
            "Architecture": _PACKAGE_ARCH,
        }
    )
    ldd_output: str = "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6\n"
    startup_status: int = 124
    #: What the application prints while ``timeout`` holds it open; written
    #: to the log a startup check reads, when it asks for one.
    startup_output: str = ""
    smoke_writes_library: bool = True
    uninstall_keeps_library: bool = True
    #: Applied to each installed tree the moment it is created, so a test can
    #: ship an installer that dropped a file and watch the check refuse it.
    damage: object = None

    commands: list[list[str]] = field(default_factory=list)
    smoke_libraries: list[Path] = field(default_factory=list)

    def __call__(self, command, **kwargs) -> subprocess.CompletedProcess:
        words = [str(part) for part in command]
        self.commands.append(words)
        status, stdout = self._respond(words)
        log = kwargs.get("stdout")
        if words[0] == "timeout" and hasattr(log, "write"):
            log.write(self.startup_output)
        return subprocess.CompletedProcess(words, status, stdout, "")

    # -- what each command does -------------------------------------------

    def _respond(self, words: list[str]) -> tuple[int, str]:
        joined = " ".join(words)
        if "smoke_frozen_app.py" in joined:
            if "--keep-data" in words and self.smoke_writes_library:
                keep = Path(words[words.index("--keep-data") + 1])
                self.smoke_libraries.append(smoke_library(keep))
            return 0, ""
        if words[0] == "dpkg-deb" and "--field" in words:
            return 0, self.package_fields.get(words[-1], "") + "\n"
        if words[0] == "dpkg-deb" and "--extract" in words:
            self._damage(debian_tree(Path(words[-1])).parent)
            return 0, ""
        if words[0] == "tar":
            destination = Path(words[words.index("-C") + 1])
            self._damage(portable_bundle(destination) / APP_DISPLAY_NAME)
            return 0, ""
        if words[0] == "ldd":
            return 0, self.ldd_output
        if words[0] == "timeout":
            return self.startup_status, ""
        if words[0].endswith(f"Uninstall {APP_DISPLAY_NAME}.exe"):
            shutil.rmtree(Path(words[0]).parent, ignore_errors=True)
            if not self.uninstall_keeps_library:
                for library in self.smoke_libraries:
                    shutil.rmtree(library, ignore_errors=True)
            return 0, ""
        if "/S" in words and any(part.startswith("/D=") for part in words):
            target = Path(
                next(part for part in words if part.startswith("/D="))[len("/D="):]
            )
            one_folder_installation(target, f"{APP_DISPLAY_NAME}.exe")
            (target / f"Uninstall {APP_DISPLAY_NAME}.exe").write_bytes(b"nsis")
            self._damage(target)
            return 0, ""
        return 0, ""

    def _damage(self, directory: Path) -> None:
        if self.damage is not None:
            self.damage(directory)

    # -- reading back what it was asked to do ------------------------------

    def ran(self, needle: str) -> list[list[str]]:
        """Every command with ``needle`` somewhere in it."""
        return [
            words for words in self.commands
            if any(needle in part for part in words)
        ]


def verification_run(kind: str, root: Path, monkeypatch, **options):
    """Run one platform's verification for real against a faked machine."""
    from scripts import verify_installer as verify

    monkeypatch.setattr(
        verify.shutil, "which", lambda name: f"/usr/bin/{name}")
    shell = FakeShell(**options)
    monkeypatch.setattr(verify.subprocess, "run", shell)

    scratch = root / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    artifact = root / ARTIFACT_NAMES[kind]
    artifact.write_bytes(b"built artifact")

    if kind == "macos":
        application = macos_application(root / "app")
        if shell.damage is not None:
            shell.damage(application)
        report = verify.verify_macos(
            artifact, app=application, scratch=scratch)
    elif kind == "windows":
        report = verify.verify_windows(artifact, scratch=scratch)
    elif kind == "linux":
        report = verify.verify_linux_package(artifact, scratch=scratch)
    elif kind == "portable":
        report = verify.verify_linux_portable(artifact, scratch=scratch)
    else:  # pragma: no cover - a typo in a test, not a code path
        raise AssertionError(f"There is no {kind} artifact")
    return report, shell


def installed_root(directory: Path) -> Path:
    """The directory holding `web/`, wherever this artifact keeps it."""
    app = directory / "Contents" / "Resources"
    return app if app.is_dir() else directory / "_internal"
