"""Build an offline type-2 AppImage around the glibc 2.34 PyInstaller freeze."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from desktop.build.release_checksums import linux_appimage_name
from desktop.version import APP_DISPLAY_NAME

# Immutable upstream GitHub release asset IDs are listed in the packaging guide.
TOOL_SHA256 = "e8c1169c4af66c3184d7ee110713d4be04befe671fa358e2c1591ee840553b03"
RUNTIME_SHA256 = "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46"


def _input(variable, digest):
    value = os.environ.get(variable)
    if not value:
        raise RuntimeError(f"Set {variable} to the pinned x86-64 file (docs/reference/installing.md)")
    path = Path(value).resolve(strict=True)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise RuntimeError(f"{variable} SHA-256 mismatch: {path}")
    return path


def runtime_command(image):
    # Docker Desktop on ARM may reject the AppImage ELF identification bytes
    # before Rosetta starts it. An explicit Linux user-mode emulator accepts them.
    emulator = os.environ.get("CARTOVOX_APPIMAGE_EMULATOR")
    return [emulator, image] if emulator else [image]


def stage(source, appdir):
    from desktop.build.build import LINUX_INSTALLER, ROOT

    binary = appdir / "usr/lib/cartovox"
    shutil.copytree(source, binary, symlinks=True)
    (appdir / "usr/bin").mkdir()
    (appdir / "usr/bin/cartovox").symlink_to("../lib/cartovox/" + APP_DISPLAY_NAME)
    (appdir / "AppRun").symlink_to("usr/bin/cartovox")
    for path, src in [
        ("usr/share/applications/cartovox.desktop", LINUX_INSTALLER / "cartovox.desktop"),
        ("usr/share/icons/hicolor/256x256/apps/cartovox.png", ROOT / "assets/app-icon/CartoVox-256.png"),
        ("usr/share/mime/packages/cartovox.xml", LINUX_INSTALLER / "cartovox-mime.xml"),
        ("usr/share/doc/cartovox/copyright", LINUX_INSTALLER / "copyright"),
    ]:
        dest = appdir / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    (appdir / "cartovox.desktop").symlink_to("usr/share/applications/cartovox.desktop")
    (appdir / "cartovox.png").symlink_to("usr/share/icons/hicolor/256x256/apps/cartovox.png")
    (appdir / ".DirIcon").symlink_to("cartovox.png")


def build():
    from desktop.build.build import (
        APP_DIST, INSTALLER_DIST, linux_architecture_tags, verify_frozen_linux_python,
        verify_frozen_linux_system_libraries,
    )
    if sys.platform != "linux" or linux_architecture_tags()[0] != "x64":
        raise RuntimeError("The CartoVox AppImage requires the x86-64 Linux compatibility build")
    tool = _input("CARTOVOX_APPIMAGETOOL", TOOL_SHA256)
    runtime = _input("CARTOVOX_APPIMAGE_RUNTIME", RUNTIME_SHA256)
    source = APP_DIST / APP_DISPLAY_NAME
    verify_frozen_linux_python(source / APP_DISPLAY_NAME)
    verify_frozen_linux_system_libraries(source / APP_DISPLAY_NAME)
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    dest = INSTALLER_DIST / linux_appimage_name()
    # On the output filesystem so a failed run leaves the previous file intact.
    with tempfile.TemporaryDirectory(prefix=".appimage-", dir=INSTALLER_DIST) as tmp:
        appdir = Path(tmp) / "CartoVox.AppDir"
        stage(source, appdir)
        image = Path(tmp) / dest.name
        subprocess.run([*runtime_command(tool), "--appimage-extract-and-run", "--no-appstream",
                        "--runtime-file", runtime, appdir, image], check=True,
                       env={**os.environ, "ARCH": "x86_64"})
        image.chmod(0o755)
        image.replace(dest)
    return dest
