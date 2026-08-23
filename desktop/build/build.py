#!/usr/bin/env python3
"""Freeze Atlas Studio and optionally create a native platform installer."""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
BUILD_ROOT = DESKTOP / ".build"
APP_DIST = DESKTOP / "dist" / "app"
INSTALLER_DIST = DESKTOP / "dist" / "installers"
SPEC = Path(__file__).with_name("atlas_studio.spec")
NSIS_SCRIPT = DESKTOP / "installer" / "windows" / "atlas-studio.nsi"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.version import APP_DISPLAY_NAME, APP_VERSION


def run(command: list[str]) -> None:
    print("+", " ".join(command), flush=True)
    environment = os.environ.copy()
    # Do not scatter tool caches through a contributor's home directory.
    # Keeping them beside the other ignored build state also works in locked
    # down CI and sandboxed development environments.
    environment.setdefault(
        "PYINSTALLER_CONFIG_DIR", str(BUILD_ROOT / "pyinstaller-config")
    )
    environment.setdefault("MPLCONFIGDIR", str(BUILD_ROOT / "matplotlib"))
    subprocess.run(command, cwd=ROOT, check=True, env=environment)


def validate_release_tag(tag: str) -> None:
    """Prevent a GitHub tag from publishing installers with another version."""
    expected = f"v{APP_VERSION}"
    if tag != expected:
        raise RuntimeError(
            f"Release tag {tag!r} does not match desktop APP_VERSION {expected!r}"
        )


def write_windows_version_info() -> Path:
    """Render PyInstaller's Windows resource from the central app version."""
    major, minor, patch = (int(part) for part in APP_VERSION.split("."))
    destination = BUILD_ROOT / "windows_version_info.txt"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({major}, {minor}, {patch}, 0),
    prodvers=({major}, {minor}, {patch}, 0),
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
    subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Atlas Studio Project'),
      StringStruct('FileDescription', 'Atlas Studio fantasy world generator'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', '{APP_DISPLAY_NAME}'),
      StringStruct('OriginalFilename', '{APP_DISPLAY_NAME}.exe'),
      StringStruct('ProductName', '{APP_DISPLAY_NAME}'),
      StringStruct('ProductVersion', '{APP_VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )
    return destination


def macos_architecture_tag(machine: str | None = None) -> str:
    """Return the release filename architecture for this macOS build."""
    machine = (machine or platform.machine()).strip().lower()
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    if machine in {"x86_64", "amd64"}:
        return "x64"
    raise RuntimeError(f"Unsupported macOS build architecture: {machine or 'unknown'}")


def freeze() -> Path:
    """Create the platform-native one-folder application bundle."""
    # Keep release-tag validation dependency-free in the publishing job.
    from desktop.build.make_icons import generate_icons

    generate_icons(BUILD_ROOT / "icons")
    write_windows_version_info()
    run([
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(APP_DIST),
        "--workpath",
        str(BUILD_ROOT / "pyinstaller"),
        str(SPEC),
    ])
    if sys.platform == "darwin":
        output = APP_DIST / f"{APP_DISPLAY_NAME}.app"
    elif sys.platform.startswith("win"):
        output = APP_DIST / APP_DISPLAY_NAME / f"{APP_DISPLAY_NAME}.exe"
    else:
        output = APP_DIST / APP_DISPLAY_NAME / APP_DISPLAY_NAME
    if not output.exists():
        raise FileNotFoundError(f"PyInstaller did not create {output}")
    return output


def _macos_installer() -> Path:
    app = APP_DIST / f"{APP_DISPLAY_NAME}.app"
    if not app.is_dir():
        raise FileNotFoundError(f"Build the application first: {app}")
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    architecture = macos_architecture_tag()
    destination = INSTALLER_DIST / (
        f"Atlas-Studio-{APP_VERSION}-macOS-{architecture}.dmg"
    )
    staging = BUILD_ROOT / "dmg-staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        shutil.copytree(app, staging / app.name, symlinks=True)
        os.symlink("/Applications", staging / "Applications")
        run([
            "hdiutil", "create",
            "-volname", APP_DISPLAY_NAME,
            "-srcfolder", str(staging),
            "-ov", "-format", "UDZO",
            str(destination),
        ])
        signing_identity = os.environ.get(
            "ATLAS_MACOS_CODESIGN_IDENTITY", ""
        ).strip()
        if signing_identity:
            run([
                "codesign", "--force", "--timestamp", "--sign",
                signing_identity, str(destination),
            ])
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return destination


def _windows_installer() -> Path:
    source = APP_DIST / APP_DISPLAY_NAME
    executable = source / f"{APP_DISPLAY_NAME}.exe"
    if not executable.is_file():
        raise FileNotFoundError(f"Build the application first: {executable}")
    makensis = shutil.which("makensis")
    if not makensis:
        common = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
        candidate = common / "NSIS" / "makensis.exe"
        makensis = str(candidate) if candidate.is_file() else None
    if not makensis:
        raise RuntimeError("NSIS makensis is required to build the Windows installer")
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    destination = INSTALLER_DIST / f"Atlas-Studio-{APP_VERSION}-Windows-Setup.exe"
    run([
        makensis,
        f"/DAPP_VERSION={APP_VERSION}",
        f"/DSOURCE_DIR={source}",
        f"/DOUTPUT_FILE={destination}",
        str(NSIS_SCRIPT),
    ])
    return destination


def installer() -> Path:
    if sys.platform == "darwin":
        return _macos_installer()
    if sys.platform.startswith("win"):
        return _windows_installer()
    raise RuntimeError("Installers are currently supported on macOS and Windows")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--installer", action="store_true",
        help="also wrap the frozen app in a DMG or Windows Setup executable",
    )
    parser.add_argument(
        "--skip-freeze", action="store_true",
        help="reuse an existing frozen app when creating an installer",
    )
    parser.add_argument(
        "--check-release-tag",
        metavar="TAG",
        help="validate TAG against APP_VERSION, then exit without building",
    )
    args = parser.parse_args()

    if args.check_release_tag:
        validate_release_tag(args.check_release_tag)
        print(f"Release tag matches Atlas Studio {APP_VERSION}")
        return 0

    if not args.skip_freeze:
        frozen = freeze()
        print(f"Built application: {frozen}")
    if args.installer:
        artifact = installer()
        print(f"Built installer: {artifact}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
