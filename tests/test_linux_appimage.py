"""Single-file Linux packaging keeps the frozen onedir relocatable and self-contained."""
import hashlib

import pytest

from desktop.build import linux_appimage as appimage
from desktop.build.release_checksums import desktop_matrix_names, linux_appimage_name
from desktop.build.release_orchestrator import current_platform_asset_names
from desktop.linux_update import detect_install
from desktop.updates import platform_asset
from scripts.verify_installer import VerificationError, verify_linux_appimage


def test_appdir_launches_from_any_directory_and_forwards_project(tmp_path):
    import subprocess
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    program = frozen / "CartoVox"
    program.write_text('#!/bin/sh\nprintf "%s" "$1"\n')
    program.chmod(0o755)
    (frozen / "link").symlink_to("CartoVox")
    appdir = tmp_path / "A path with spaces.AppDir"
    appimage.stage(frozen, appdir)
    entry = appdir / "AppRun"
    assert (entry.resolve().parent / "link").is_symlink()
    assert (appdir / ".DirIcon").resolve().read_bytes().startswith(b"\x89PNG")
    assert "Exec=cartovox %F" in (appdir / "cartovox.desktop").read_text()
    assert subprocess.check_output([entry, "My World.cartovox"], cwd=tmp_path) == b"My World.cartovox"
    assert detect_install(entry.resolve(), frozen=True) is None
    assert platform_asset("linux", "x86_64", executable=entry.resolve()) is None


def test_inputs_and_release_matrix(tmp_path, monkeypatch):
    tool = tmp_path / "tool"
    tool.write_bytes(b"pinned")
    monkeypatch.setenv("TOOL", str(tool))
    assert appimage._input("TOOL", hashlib.sha256(b"pinned").hexdigest()) == tool
    with pytest.raises(RuntimeError, match="SHA-256"):
        appimage._input("TOOL", "0" * 64)
    assert linux_appimage_name("1.1") not in desktop_matrix_names("1.1")
    assert current_platform_asset_names("1.1.1", system="Linux", machine="x86_64", appimage=True) == [
        linux_appimage_name("1.1.1")]
    tool.chmod(0o755)
    with pytest.raises(VerificationError, match="type-2"):
        verify_linux_appimage(tool, scratch=tmp_path)
