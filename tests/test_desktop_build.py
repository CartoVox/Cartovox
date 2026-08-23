import pytest
from pathlib import Path

from desktop.build.build import (
    macos_architecture_tag,
    validate_release_tag,
    write_windows_version_info,
)
from desktop.build.make_icons import generate_icons, render_icon
from desktop.version import APP_BUNDLE_ID, APP_DISPLAY_NAME, APP_VERSION


def test_icon_renderer_produces_scalable_rgba_artwork():
    icon = render_icon(128)
    assert icon.mode == "RGBA"
    assert icon.size == (128, 128)
    assert icon.getbbox() is not None


def test_platform_icon_files_are_generated_without_sdk_tools(tmp_path):
    mac_icon = generate_icons(tmp_path / "mac", platform="darwin")
    windows_icon = generate_icons(tmp_path / "windows", platform="win32")
    assert mac_icon.suffix == ".icns" and mac_icon.stat().st_size > 0
    assert windows_icon.suffix == ".ico" and windows_icon.stat().st_size > 0


def test_release_metadata_is_installer_safe():
    assert APP_DISPLAY_NAME == "Atlas Studio"
    assert APP_BUNDLE_ID == "io.github.harsit14.atlas-studio"
    parts = APP_VERSION.split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_windows_resource_uses_central_version(tmp_path, monkeypatch):
    monkeypatch.setattr("desktop.build.build.BUILD_ROOT", tmp_path)
    resource = write_windows_version_info().read_text(encoding="utf-8")
    assert f"StringStruct('ProductVersion', '{APP_VERSION}')" in resource
    expected_file_version = ", ".join(APP_VERSION.split("."))
    assert f"filevers=({expected_file_version}, 0)" in resource


def test_windows_installer_fallback_matches_central_version():
    root = Path(__file__).resolve().parents[1]
    script = (root / "desktop" / "installer" / "windows" / "atlas-studio.nsi").read_text(
        encoding="utf-8"
    )
    assert f'!define APP_VERSION "{APP_VERSION}"' in script
    assert 'FindWindow $0 "" "Atlas Studio"' in script
    assert "fully close Atlas Studio" in script


def test_release_tag_must_match_central_version():
    validate_release_tag(f"v{APP_VERSION}")
    with pytest.raises(RuntimeError, match="does not match"):
        validate_release_tag("v99.0.0")


def test_macos_installer_architecture_names_are_explicit():
    assert macos_architecture_tag("arm64") == "arm64"
    assert macos_architecture_tag("aarch64") == "arm64"
    assert macos_architecture_tag("x86_64") == "x64"
    with pytest.raises(RuntimeError, match="Unsupported"):
        macos_architecture_tag("powerpc")


def test_frozen_app_bundles_the_beta_public_key():
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "atlas_studio.spec").read_text(
        encoding="utf-8"
    )
    assert '"beta_access" / "public_key.json"' in spec
    assert (root / "desktop" / "beta_access" / "public_key.json").is_file()
