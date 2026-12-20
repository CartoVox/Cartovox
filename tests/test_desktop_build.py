import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import Request

import pytest

from installer_fixtures import ROOT, installed_root, verification_run
from scripts import verify_installer
from scripts.verify_installer import BUNDLED_FONTS, VerificationError
import desktop.build.release_orchestrator as release_orchestrator
import desktop.build.build as desktop_build
from desktop.build.build import (
    LINUX_PORTABLE_GLIBC,
    LINUX_PYTHON_VERSION,
    linux_architecture_tags,
    macos_architecture_tag,
    stage_linux_package,
    stage_linux_portable,
    validate_linux_build_python,
    validate_release_tag,
    verify_frozen_source_hidden,
    usage_service_url,
    verify_frozen_licence_documents,
    verify_frozen_linux_python,
    verify_frozen_linux_system_libraries,
    verify_frozen_qt_binding,
    verify_frozen_web_assets,
    windows_license_text,
    write_windows_version_info,
)
from desktop.build.verify_linux_compat import (
    parse_glibc_versions,
    parse_needed_cxx_versions,
    version_tuple,
)
from desktop.build.linux_system_libraries import (
    REQUIRED_FROM_SYSTEM,
    SYSTEM_LIBRARIES,
    drop_system_libraries,
)
from PIL import Image

from desktop.build.make_icons import generate_icons, render_icon
from desktop.build.smoke_frozen_app import RUNTIME_ASSETS, verify_runtime_assets
from desktop.build.release_checksums import (
    desktop_matrix_names,
    parse_manifest,
    portable_linux_name,
    release_assets,
    require_matrix,
    verify_manifest,
    write_manifest,
)
from desktop.version import (APP_BUNDLE_ID, APP_DISPLAY_NAME, APP_VERSION, RELEASE_NAME,
                             installer_stem, release_name)


def test_stable_release_and_patch_use_their_expected_display_and_installer_names():
    assert release_name("1.0.0") == "CartoVox 1.0"
    assert installer_stem("1.0.0") == "CartoVox-1.0"
    assert release_name("1.0.1") == "CartoVox 1.0.1"
    assert installer_stem("1.0.1") == "CartoVox-1.0.1"
    assert RELEASE_NAME == release_name(APP_VERSION)


def test_platform_icon_files_are_generated_without_sdk_tools(tmp_path):
    mac_icon = generate_icons(tmp_path / "mac", platform="darwin")
    windows_icon = generate_icons(tmp_path / "windows", platform="win32")
    linux_icon = generate_icons(tmp_path / "linux", platform="linux")
    assert mac_icon.suffix == ".icns" and mac_icon.stat().st_size > 0
    assert windows_icon.suffix == ".ico" and windows_icon.stat().st_size > 0
    assert linux_icon.suffix == ".png" and linux_icon.stat().st_size > 0


def test_release_metadata_is_installer_safe():
    assert APP_DISPLAY_NAME == "CartoVox"
    assert APP_BUNDLE_ID == "io.github.harsit14.cartovox"
    # A minor release has two numbers (1.1), a patch three (1.1.1).
    parts = APP_VERSION.split(".")
    assert len(parts) in (2, 3)
    assert all(part.isdigit() for part in parts)


def test_windows_resource_uses_central_version(tmp_path, monkeypatch):
    monkeypatch.setattr("desktop.build.build.BUILD_ROOT", tmp_path)
    resource = write_windows_version_info().read_text(encoding="utf-8")
    assert f"StringStruct('FileDescription', '{APP_DISPLAY_NAME}')" in resource
    assert "CartoVox fantasy world generator" not in resource
    assert f"StringStruct('ProductVersion', '{APP_VERSION}')" in resource
    numbers = (APP_VERSION.split(".") + ["0"])[:3]
    expected_file_version = ", ".join(numbers)
    assert f"filevers=({expected_file_version}, 0)" in resource


def test_windows_installer_fallback_matches_central_version():
    root = Path(__file__).resolve().parents[1]
    script = (root / "desktop" / "installer" / "windows" / "cartovox.nsi").read_text(
        encoding="utf-8"
    )
    assert f'!define APP_VERSION "{APP_VERSION}"' in script
    # Windows' installed-apps list shows the release name, not the number.
    assert f'!define RELEASE_NAME "{RELEASE_NAME}"' in script
    assert '"DisplayVersion" "${RELEASE_NAME}"' in script
    assert 'Icon "${ICON_FILE}"' in script
    assert 'UninstallIcon "${ICON_FILE}"' in script
    # A running CartoVox is found by the mutex it holds (desktop/launcher.py),
    # not its window title, which carries the version; a silent update
    # never waits on the question.
    from desktop.launcher import RUNNING_MUTEX
    assert f'OpenMutexW(i 0x00100000, i 0, w "{RUNNING_MUTEX}")' in script
    assert "FindWindow" not in script
    assert "/SD IDCANCEL IDRETRY atlas_running" in script
    assert "fully close CartoVox" in script


def test_windows_setup_offers_only_a_verified_webview2_download():
    script = desktop_build.NSIS_SCRIPT.read_text(encoding="utf-8")
    detection = script.split("Function HasWebView2\n")[1].split("FunctionEnd")[0]
    assert "SetRegView 32" in detection
    for hive in ("HKCU", "HKLM"):
        assert f'ReadRegStr $0 {hive} "${{WEBVIEW2_CLIENT}}" "pv"' in detection
    offer = script.split("Function OfferWebView2\n")[1].split("FunctionEnd")[0]
    consent, transfer = offer.split("URLDownloadToFileW")
    assert "IfSilent done" in consent
    assert "Call HasWebView2" in consent and "StrCmp $0 1 done" in consent
    assert "IDNO done" in consent
    verification, install = transfer.split(" /silent /install")
    assert "Get-AuthenticodeSignature" in verification
    assert "$$s.Status -ne 'Valid'" in verification
    assert "-ne 'Microsoft Corporation'" in verification
    assert "StrCmp $0 0 install failed" in verification
    assert "Call HasWebView2" in install and "IDRETRY download" in install
    assert script.index("Call OfferWebView2") < script.index('File /r "${SOURCE_DIR}')


def compile_windows_setup(tmp_path):
    compiler = shutil.which("makensis")
    if not compiler:
        pytest.skip("NSIS compiler unavailable")
    app = tmp_path / "frozen app"
    internal = app / "_internal"
    internal.mkdir(parents=True)
    (app / "CartoVox.exe").write_bytes(b"installer compile fixture")
    licence = internal / "EULA.md"
    licence.write_text("Test licence", encoding="utf-8")
    (internal / "THIRD-PARTY-NOTICES.md").write_text("Test notices", encoding="utf-8")
    icon = tmp_path / "CartoVox.ico"
    render_icon(64).save(icon)
    output = tmp_path / "Windows Setup.exe"
    flag = "/" if os.name == "nt" else "-"
    subprocess.run([
        compiler, f"{flag}WX", f"{flag}DSOURCE_DIR={app}", f"{flag}DOUTPUT_FILE={output}",
        f"{flag}DICON_FILE={icon}", f"{flag}DLICENSE_FILE={licence}",
        f"{flag}DEULA_VERSION=3.1", f"{flag}DEULA_SHA256={'0' * 64}",
        str(desktop_build.NSIS_SCRIPT),
    ], check=True)
    return output


def test_windows_setup_compiles_with_nsis(tmp_path):
    assert compile_windows_setup(tmp_path).read_bytes().startswith(b"MZ")


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("CARTOVOX_WINDOWS_SANDBOX_TEST") != "1",
                    reason="requires an explicitly enabled, clean, elevated Windows Sandbox")
def test_windows_shared_install_lifecycle(tmp_path):
    import ctypes
    import winreg

    assert ctypes.windll.shell32.IsUserAnAdmin()
    setup = compile_windows_setup(tmp_path)
    machine = winreg.HKEY_LOCAL_MACHINE
    personal = winreg.HKEY_CURRENT_USER

    def registered(hive):
        try:
            with winreg.OpenKey(hive, r"Software\CartoVox", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
                return Path(winreg.QueryValueEx(key, "InstallDirectory")[0])
        except FileNotFoundError:
            return None

    # Run only in a disposable test environment without a prior install.
    assert registered(machine) is None and registered(personal) is None
    program_files = Path(os.environ.get("ProgramW6432") or os.environ["ProgramFiles"]) / "CartoVox"
    assert not program_files.exists()
    user_dir = tmp_path / "Personal CartoVox"
    # NSIS parses an unquoted trailing /D= or _?= as the remainder of the line.
    subprocess.run(f'"{setup}" /S /D={user_dir}', check=True)
    assert registered(personal) == user_dir
    for destination in (program_files, tmp_path / "Shared programs" / "CartoVox"):
        override = "" if destination == program_files else f" /D={destination}"
        subprocess.run(f'"{setup}" /AllUsers /S{override}', check=True)
        assert registered(machine) == destination
        assert (destination / "CartoVox.exe").is_file()
        with winreg.OpenKey(machine, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox",
                            0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as entry:
            assert str(destination) in winreg.QueryValueEx(entry, "UninstallString")[0]
        acl = json.loads(subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-Command",
             "$acl = Get-Acl -LiteralPath $env:CARTOVOX_TEST_PROGRAM_DIR; "
             "$sid = [System.Security.Principal.SecurityIdentifier]; "
             "$users = $acl.GetAccessRules($true,$true,$sid) | "
             "Where-Object { $_.IdentityReference.Value -eq 'S-1-5-32-545' }; "
             "@{owner=$acl.GetOwner($sid).Value; protected=$acl.AreAccessRulesProtected; "
             "rights=[int]$users.FileSystemRights} | ConvertTo-Json -Compress"],
            env={**os.environ, "CARTOVOX_TEST_PROGRAM_DIR": str(destination)}, text=True))
        assert acl["owner"] == "S-1-5-32-544" and acl["protected"]
        assert acl["rights"] & 0x20 and not acl["rights"] & 0x2  # Execute, no WriteData
        # The silent updater supplies scope only. It must recover a custom path.
        subprocess.run(f'"{setup}" /AllUsers /S', check=True)
        assert registered(machine) == destination
        sentinel = destination / "keep-me.txt"
        sentinel.write_text("Unrelated file", encoding="utf-8")
        uninstaller = destination / "Uninstall CartoVox.exe"
        subprocess.run(f'"{uninstaller}" /S _?={destination}', check=True)
        assert registered(machine) is None and registered(personal) == user_dir
        assert not (destination / "CartoVox.exe").exists() and sentinel.is_file()
        assert (user_dir / "CartoVox.exe").is_file()
        sentinel.unlink()
        # _?= keeps the uninstaller in place so the test can wait for it.
        uninstaller.unlink(missing_ok=True)
        destination.rmdir()
    subprocess.run(f'"{user_dir / "Uninstall CartoVox.exe"}" /S _?={user_dir}', check=True)
    assert registered(personal) is None


def test_windows_rebuild_clears_only_its_previous_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop_build, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(desktop_build, "APP_DIST", tmp_path)
    bundle = tmp_path / APP_DISPLAY_NAME
    bundle.mkdir()
    (bundle / "old.dll").write_bytes(b"old build")
    other = tmp_path / "keep.txt"
    other.write_bytes(b"unrelated output")

    desktop_build.prepare_windows_build_output()
    desktop_build.prepare_windows_build_output()  # A fresh build has no bundle.
    assert not bundle.exists()
    assert other.read_bytes() == b"unrelated output"


def test_windows_rebuild_removes_readonly_dll(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop_build, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(desktop_build, "APP_DIST", tmp_path)
    bundle = tmp_path / APP_DISPLAY_NAME
    bundle.mkdir()
    dll = bundle / "ClrLoader.dll"
    dll.write_bytes(b"old build")
    dll.chmod(stat.S_IREAD)
    original_rmtree = desktop_build.shutil.rmtree

    def windows_unlink(path):
        if not Path(path).stat().st_mode & stat.S_IWRITE:
            raise PermissionError(13, "Access is denied", str(path))
        Path(path).unlink()

    def windows_rmtree(path, *, onexc):
        try:
            windows_unlink(dll)
        except PermissionError as error:
            onexc(windows_unlink, str(dll), error)
        original_rmtree(path)

    monkeypatch.setattr(desktop_build.shutil, "rmtree", windows_rmtree)
    desktop_build.prepare_windows_build_output()
    assert not bundle.exists()


@pytest.mark.parametrize("readonly", [False, True])
def test_windows_locked_dll_stops_before_compilation(tmp_path, monkeypatch, readonly):
    monkeypatch.setattr(desktop_build, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(desktop_build, "APP_DIST", tmp_path)
    bundle = tmp_path / APP_DISPLAY_NAME
    bundle.mkdir()
    dll = bundle / "ClrLoader.dll"
    dll.write_bytes(b"loaded DLL")
    if readonly:
        dll.chmod(stat.S_IREAD)

    def locked_unlink(path):
        raise PermissionError(13, "Access is denied", str(path))

    def windows_rmtree(path, *, onexc):
        try:
            locked_unlink(dll)
        except PermissionError as error:
            onexc(locked_unlink, str(dll), error)

    monkeypatch.setattr(desktop_build.shutil, "rmtree", windows_rmtree)
    monkeypatch.setattr(desktop_build, "write_build_provenance", lambda *a, **kw:
                        pytest.fail("Build inputs must not change while locked"))
    monkeypatch.setattr(desktop_build, "run", lambda *a, **kw:
                        pytest.fail("PyInstaller must not run while locked"))
    with pytest.raises(RuntimeError, match="Close CartoVox") as error:
        desktop_build.freeze()
    assert str(dll) in str(error.value)
    assert "Compilation has not started" in str(error.value)
    assert dll.read_bytes() == b"loaded DLL"


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_windows_cleanup_does_not_touch_other_platforms(tmp_path, monkeypatch, platform):
    monkeypatch.setattr(desktop_build, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(desktop_build, "APP_DIST", tmp_path)
    bundle = tmp_path / APP_DISPLAY_NAME
    bundle.mkdir()
    monkeypatch.setattr(desktop_build.shutil, "rmtree", lambda *a, **kw:
                        pytest.fail("Windows cleanup must not run on this OS"))
    desktop_build.prepare_windows_build_output()
    assert bundle.is_dir()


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


def test_linux_installer_architecture_names_are_explicit():
    assert linux_architecture_tags("x86_64") == ("x64", "amd64")
    assert linux_architecture_tags("amd64") == ("x64", "amd64")
    assert linux_architecture_tags("aarch64") == ("arm64", "arm64")
    with pytest.raises(RuntimeError, match="Unsupported"):
        linux_architecture_tags("riscv64")


def test_linux_release_runtime_is_pinned_to_python_314():
    assert LINUX_PYTHON_VERSION == (3, 14)
    validate_linux_build_python((3, 14, 8))
    with pytest.raises(RuntimeError, match="must be frozen with CPython 3.14"):
        validate_linux_build_python((3, 13, 16))


def test_frozen_linux_runtime_rejects_other_python_versions(tmp_path):
    executable = tmp_path / "CartoVox" / "CartoVox"
    internal = executable.parent / "_internal"
    internal.mkdir(parents=True)
    executable.write_bytes(b"binary")
    expected = internal / "libpython3.14.so.1.0"
    expected.write_bytes(b"python 3.14")
    assert verify_frozen_linux_python(executable) == expected

    expected.unlink()
    (internal / "libpython3.13.so.1.0").write_bytes(b"python 3.13")
    with pytest.raises(RuntimeError, match="expected only libpython3.14.so"):
        verify_frozen_linux_python(executable)


def test_linux_package_tree_has_native_launcher_metadata(tmp_path, monkeypatch):
    source = tmp_path / "frozen" / "CartoVox"
    source.mkdir(parents=True)
    executable = source / "CartoVox"
    executable.write_text("frozen binary", encoding="utf-8")
    executable.chmod(0o755)
    (source / "_internal").mkdir()
    (source / "_internal" / "sentinel").write_text("bundled", encoding="utf-8")
    monkeypatch.setattr(desktop_build, "BUILD_ROOT", tmp_path / "build")

    staging = stage_linux_package(source, tmp_path / "package", "amd64")

    wrapper = staging / "usr" / "bin" / "cartovox"
    desktop_entry = (
        staging / "usr" / "share" / "applications" / "cartovox.desktop"
    )
    icon = (
        staging / "usr" / "share" / "icons" / "hicolor" / "512x512"
        / "apps" / "cartovox.png"
    )
    control = (staging / "DEBIAN" / "control").read_text(encoding="utf-8")
    assert 'exec "/opt/cartovox/CartoVox" "$@"' in wrapper.read_text()
    assert "Exec=cartovox" in desktop_entry.read_text(encoding="utf-8")
    # A double-clicked .cartovox project opens in CartoVox.
    assert "Exec=cartovox %F" in desktop_entry.read_text(encoding="utf-8")
    assert "MimeType=application/x-cartovox;" in desktop_entry.read_text(encoding="utf-8")
    mime = (staging / "usr" / "share" / "mime" / "packages" / "cartovox.xml").read_text(
        encoding="utf-8")
    assert '<mime-type type="application/x-cartovox">' in mime
    assert '<glob pattern="*.cartovox"' in mime
    for script_name in ("postinst", "postrm"):
        script = (staging / "DEBIAN" / script_name).read_text(encoding="utf-8")
        assert "update-mime-database /usr/share/mime" in script
    assert icon.is_file() and icon.stat().st_size > 0
    assert "Package: cartovox" in control
    assert f"Version: {APP_VERSION}" in control
    assert "Architecture: amd64" in control
    depends = {
        name.strip().split(" ")[0]
        for line in control.splitlines() if line.startswith("Depends:")
        for name in line.removeprefix("Depends:").split(",")
    }
    for dependency in (
        "libatomic1", "libxcb-cursor0", "libxcb-icccm4", "libxcb-image0",
        "libxcb-keysyms1", "libxcb-render-util0", "libxcb-xkb1",
        "libxkbcommon-x11-0",
        # The freeze leaves these to the system now; the package has to ask.
        "libgbm1", "libdrm2", "libegl1", "libstdc++6", "libgcc-s1",
        "libfontconfig1", "libfreetype6", "libexpat1", "libdbus-1-3",
        "libglib2.0-0", "libxshmfence1",
    ):
        assert dependency in depends, dependency
    # Qt 6.10+ wheels are built for glibc 2.34 and GCC 11's libstdc++.
    assert f"libc6 (>= {LINUX_PORTABLE_GLIBC})" in control
    assert "libstdc++6 (>= 11)" in control
    # Windows filesystems do not expose POSIX execute bits even after chmod.
    # The real Linux build validates them again inside the staged .deb.
    if os.name != "nt":
        assert wrapper.stat().st_mode & 0o111
        assert (staging / "DEBIAN" / "postinst").stat().st_mode & 0o111
        assert (staging / "DEBIAN" / "postrm").stat().st_mode & 0o111


def test_linux_portable_bundle_is_relocatable_and_documents_compatibility(
    tmp_path,
):
    source = tmp_path / "frozen" / "CartoVox"
    source.mkdir(parents=True)
    executable = source / "CartoVox"
    executable.write_text("frozen binary", encoding="utf-8")
    executable.chmod(0o755)
    (source / "_internal").mkdir()
    (source / "_internal" / "sentinel").write_text("bundled", encoding="utf-8")

    staging = stage_linux_portable(source, tmp_path / "portable")

    launcher = staging / "run-cartovox"
    diagnostic = staging / "check-runtime.sh"
    readme = (staging / "README.txt").read_text(encoding="utf-8")
    assert (staging / "CartoVox" / "CartoVox").is_file()
    assert 'ATLAS_PORTABLE_DIR/CartoVox/CartoVox' in launcher.read_text()
    diagnostic_text = diagnostic.read_text(encoding="utf-8")
    assert "libqxcb.so" in diagnostic_text
    assert "libpython3.14.so" in diagnostic_text
    assert "QtWebEngineProcess" in diagnostic_text
    assert "LD_LIBRARY_PATH" in diagnostic_text
    assert f"glibc {LINUX_PORTABLE_GLIBC}" in readme
    assert f"CartoVox {APP_VERSION}" in readme
    if os.name != "nt":
        assert launcher.stat().st_mode & 0o111
        assert diagnostic.stat().st_mode & 0o111


def test_glibc_symbol_parser_orders_patch_versions():
    versions = parse_glibc_versions(
        "GLIBC_2.17 GLIBC_2.3.4 GLIBC_PRIVATE GLIBCXX_3.4.30 GLIBC_2.28"
    )
    assert versions == {(2, 17, 0), (2, 3, 4), (2, 28, 0)}
    assert version_tuple("2.28") == (2, 28, 0)
    assert version_tuple("2.3.4") == (2, 3, 4)


def test_cxx_ceiling_counts_what_an_object_needs_not_what_it_defines():
    """A libstdc++ defines every GLIBCXX up to its own; only needs count."""
    output = (
        "Version symbols section '.gnu.version' contains 3 entries:\n"
        "  000:   0 (*local*)  5 (GLIBCXX_3.4.30)\n"
        "Version definition section '.gnu.version_d' contains 2 entries:\n"
        "  0x0038: Rev: 1  Flags: none  Index: 3  Cnt: 2  Name: GLIBCXX_3.4.30\n"
        "Version needs section '.gnu.version_r' contains 2 entries:\n"
        " Addr: 0x0  Offset: 0x0  Link: 6 (.dynstr)\n"
        "  000000: Version: 1  File: libstdc++.so.6  Cnt: 2\n"
        "  0x0010:   Name: GLIBCXX_3.4.22  Flags: none  Version: 5\n"
        "  0x0020:   Name: CXXABI_1.3.11  Flags: none  Version: 4\n"
        "  0x0030:   Name: GLIBCXX_3.4  Flags: none  Version: 3\n"
        "  000000: Version: 1  File: libc.so.6  Cnt: 1\n"
        "  0x0040:   Name: GLIBC_2.28  Flags: none  Version: 2\n"
    )
    assert parse_needed_cxx_versions(output) == {
        "GLIBCXX": (3, 4, 22), "CXXABI": (1, 3, 11)}
    assert parse_needed_cxx_versions("no version information") == {}


def test_the_linux_freeze_leaves_the_system_stack_to_the_system():
    """Delta V7 shipped AlmaLinux 8's libstdc++, libgbm and fontconfig in
    `_internal`, which the bootloader searches first -- so a current Mesa
    could not load at all. The spec drops them by file name; a wheel's
    private, hashed copy and the xcb-util libraries Qt needs still ship."""
    toc = [
        ("libstdc++.so.6", "/usr/lib64/libstdc++.so.6", "BINARY"),
        ("libgbm.so.1", "/usr/lib64/libgbm.so.1", "BINARY"),
        ("libfontconfig.so.1", "/usr/lib64/libfontconfig.so.1", "BINARY"),
        (".libgnutls.so.30.hmac", "/usr/lib64/.libgnutls.so.30.hmac", "DATA"),
        ("libfreetype-9fc94c80.so.6.20.6",
         "pillow.libs/libfreetype-9fc94c80.so.6.20.6", "SYMLINK"),
        ("libxcb-cursor.so.0", "/usr/lib64/libxcb-cursor.so.0", "BINARY"),
        ("PySide6/Qt/lib/libQt6Core.so.6", "site/libQt6Core.so.6", "BINARY"),
        ("libpython3.14.so.1.0", "/opt/python/lib/libpython3.14.so.1.0", "BINARY"),
    ]
    kept, dropped = drop_system_libraries(toc)
    assert [entry[0] for entry in dropped] == [
        "libstdc++.so.6", "libgbm.so.1", "libfontconfig.so.1",
        ".libgnutls.so.30.hmac"]
    assert [entry[0] for entry in kept] == [
        "libfreetype-9fc94c80.so.6.20.6", "libxcb-cursor.so.0",
        "PySide6/Qt/lib/libQt6Core.so.6", "libpython3.14.so.1.0"]
    # The libraries Qt's XCB plugin is given explicitly must never be on it.
    portable_script = (ROOT / "scripts" / "build_linux_portable.sh").read_text()
    for explicit in ("libxcb-cursor.so.0", "libxcb-icccm.so.4",
                     "libxkbcommon-x11.so.0"):
        assert explicit in portable_script
        assert explicit not in SYSTEM_LIBRARIES
    assert set(REQUIRED_FROM_SYSTEM) <= set(SYSTEM_LIBRARIES)
    spec = (ROOT / "desktop" / "build" / "cartovox.spec").read_text()
    assert "drop_system_libraries(BINARIES)" in spec
    assert "COLLECT(\n    executable,\n    BINARIES,\n    DATAS," in spec


def test_a_linux_freeze_that_carries_a_system_library_is_refused(tmp_path):
    executable = tmp_path / "CartoVox" / "CartoVox"
    internal = executable.parent / "_internal"
    (internal / "pillow.libs").mkdir(parents=True)
    executable.write_bytes(b"frozen")
    (internal / "libxcb-cursor.so.0").write_bytes(b"qt needs this")
    (internal / "pillow.libs" / "libfreetype-9fc94c80.so.6.20.6").write_bytes(b"private")
    assert verify_frozen_linux_system_libraries(executable) == internal

    (internal / "PySide6" / "Qt" / "lib").mkdir(parents=True)
    (internal / "PySide6" / "Qt" / "lib" / "libstdc++.so.6").write_bytes(b"gcc 8")
    (internal / "libgbm.so.1").write_bytes(b"mesa 23")
    with pytest.raises(RuntimeError) as refused:
        verify_frozen_linux_system_libraries(executable)
    message = str(refused.value)
    assert "PySide6/Qt/lib/libstdc++.so.6" in message
    assert "libgbm.so.1" in message
    assert "libxcb-cursor" not in message and "libfreetype-9fc94c80" not in message


def _check_runtime_hint(soname: str) -> str:
    import subprocess
    script = (ROOT / "desktop" / "installer" / "linux" / "check-runtime.sh").read_text()
    start = script.index("atlas_hint() {")
    end = script.index("\n}\n", start) + 3
    return subprocess.run(
        ["sh", "-c", script[start:end] + f'\natlas_hint "{soname}"\n'],
        capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.skipif(os.name == "nt", reason="the runtime check is a POSIX shell script")
def test_check_runtime_names_what_to_install_for_every_system_library():
    """A library the bundle now takes from the system gets a real hint, not
    the generic fallback, wherever its distribution files it."""
    generic = _check_runtime_hint("libnot-a-real-library.so.9")
    assert generic == "install the package that provides it"
    for soname in REQUIRED_FROM_SYSTEM + (
            "libGLX.so.0", "libOpenGL.so.0", "libnss3.so", "libnspr4.so",
            "libasound.so.2", "libxcb.so.1", "libXcomposite.so.1",
            "libgobject-2.0.so.0", "libwayland-client.so.0"):
        hint = _check_runtime_hint(soname)
        assert hint and hint != generic, soname
    assert "Mesa" in _check_runtime_hint("libgbm.so.1")
    assert "GCC" in _check_runtime_hint("libstdc++.so.6")


def _fake_portable(root: Path, ldd_output: str) -> Path:
    bundle = root / "bundle"
    internal = bundle / "CartoVox" / "_internal"
    (internal / "PySide6" / "Qt" / "plugins" / "platforms").mkdir(parents=True)
    (internal / "PySide6" / "Qt" / "libexec").mkdir(parents=True)
    (internal / "libpython3.14.so.1.0").write_bytes(b"cpython")
    (internal / "PySide6" / "Qt" / "plugins" / "platforms" / "libqxcb.so").write_bytes(b"qxcb")
    (internal / "PySide6" / "Qt" / "libexec" / "QtWebEngineProcess").write_bytes(b"chromium")
    binary = bundle / "CartoVox" / "CartoVox"
    binary.write_bytes(b"frozen")
    binary.chmod(0o755)
    shutil.copy2(ROOT / "desktop" / "installer" / "linux" / "check-runtime.sh",
                 bundle / "check-runtime.sh")
    tools = root / "tools"
    tools.mkdir()
    (tools / "ldd-output").write_text(ldd_output)
    ldd = tools / "ldd"
    ldd.write_text(f"#!/bin/sh\ncat '{tools / 'ldd-output'}'\n")
    ldd.chmod(0o755)
    return bundle


def _run_check_runtime(bundle: Path):
    import subprocess
    environment = dict(os.environ)
    environment["PATH"] = f"{bundle.parent / 'tools'}:{environment['PATH']}"
    return subprocess.run(["sh", str(bundle / "check-runtime.sh")],
                          capture_output=True, text=True, env=environment)


@pytest.mark.skipif(os.name == "nt", reason="the runtime check is a POSIX shell script")
def test_check_runtime_reports_missing_and_outdated_system_libraries(tmp_path):
    resolved = (
        "\tlibEGL.so.1 => /usr/lib/libEGL.so.1 (0x1)\n"
        "\tlibgbm.so.1 => /usr/lib/libgbm.so.1 (0x2)\n"
        "\tlibfontconfig.so.1 => /usr/lib/libfontconfig.so.1 (0x3)\n"
        "\tlibstdc++.so.6 => /usr/lib/libstdc++.so.6 (0x4)\n"
    )
    healthy = _run_check_runtime(_fake_portable(tmp_path / "ok", resolved))
    assert healthy.returncode == 0, healthy.stderr
    assert "System libgbm.so.1: /usr/lib/libgbm.so.1" in healthy.stdout
    assert "System libstdc++.so.6: /usr/lib/libstdc++.so.6" in healthy.stdout
    assert "OK:" in healthy.stdout

    missing = _run_check_runtime(_fake_portable(tmp_path / "missing", (
        "\tlibgbm.so.1 => not found\n"
        "\tlibfontconfig.so.1 => not found\n"
        "\tlibEGL.so.1 => /usr/lib/libEGL.so.1 (0x1)\n")))
    assert missing.returncode == 1
    assert "libgbm.so.1: Mesa's GBM buffer library" in missing.stderr
    assert "libfontconfig.so.1: Fontconfig" in missing.stderr
    assert "OK:" not in missing.stdout

    outdated = _run_check_runtime(_fake_portable(tmp_path / "outdated", (
        "/x/QtWebEngineProcess: /usr/lib64/libstdc++.so.6: version "
        "`GLIBCXX_3.4.22' not found (required by /x/libQt6Core.so.6)\n"
        + resolved)))
    assert outdated.returncode == 1
    assert "/usr/lib64/libstdc++.so.6 lacks GLIBCXX_3.4.22" in outdated.stderr
    assert "GCC C++ runtime" in outdated.stderr


@pytest.mark.skipif(os.name == "nt", reason="the runtime check is a POSIX shell script")
@pytest.mark.parametrize("glibc, supported", [
    ("2.31", False), ("2.33", False), ("2.34", True), ("2.35", True), ("2.41", True)])
def test_check_runtime_names_the_glibc_floor_on_an_older_system(
        tmp_path, glibc, supported):
    """Qt 6.10+ needs glibc 2.34; an older system hears that, not a list of
    every Qt library ldd could not load."""
    bundle = _fake_portable(tmp_path, "\tlibEGL.so.1 => /usr/lib/libEGL.so.1 (0x1)\n")
    getconf = tmp_path / "tools" / "getconf"
    getconf.write_text(f"#!/bin/sh\necho 'glibc {glibc}'\n")
    getconf.chmod(0o755)
    result = _run_check_runtime(bundle)
    assert f"System: glibc {glibc}" in result.stdout
    if supported:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode == 1
        assert f"needs glibc {LINUX_PORTABLE_GLIBC} or newer" in result.stderr
        assert "Ubuntu 22.04, Debian 12" in result.stderr
        assert "no longer supported" in result.stderr


def test_linux_freeze_uses_bundled_qt_backend():
    root = Path(__file__).resolve().parents[1]
    requirements = (root / "desktop" / "requirements.txt").read_text(encoding="utf-8")
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(
        encoding="utf-8"
    )
    launcher = (root / "desktop" / "launcher.py").read_text(encoding="utf-8")
    constraints = (root / "desktop" / "build" / "constraints-py314.txt").read_text(
        encoding="utf-8"
    )
    assert 'pywebview[pyside6]>=5.4,<7; sys_platform == "linux"' in requirements
    assert 'PySide6==6.12.0; sys_platform == "linux"' in requirements
    assert "PyQt6" not in requirements
    for package in ("PySide6", "PySide6-Addons", "PySide6-Essentials", "shiboken6"):
        assert f'{package}==6.12.0; sys_platform == "linux"' in constraints
    for package in ("PySide6-WebEngine", "PySide6-Pdf"):
        assert f'{package}==6.12.0.140; sys_platform == "linux"' in constraints
    assert 'PLATFORM_IMPORTS = ["webview.platforms.qt"] if IS_LINUX else []' in spec
    assert 'PLATFORM_DATA += copy_metadata(distribution)' in spec
    assert '"third-party-licenses/qt"' in spec
    for name in desktop_build.QT_LICENSE_FILES:
        text = (desktop_build.QT_LICENSE_ROOT / name).read_text(encoding="utf-8")
        assert "GENERAL PUBLIC LICENSE" in text
    assert 'return {"gui": "qt"} if sys.platform.startswith("linux") else {}' in launcher


def test_frozen_qt_binding_enforces_platform_and_licence_policy(tmp_path):
    executable = tmp_path / "bundle" / "CartoVox" / "CartoVox"
    internal = executable.parent / "_internal"
    pyside = internal / "PySide6"
    pyside.mkdir(parents=True)
    shutil.copytree(
        desktop_build.QT_LICENSE_ROOT,
        internal / "third-party-licenses" / "qt",
    )

    assert verify_frozen_qt_binding(executable, "linux") == internal

    (internal / "third-party-licenses" / "qt" / "GPL-3.0.txt").write_text(
        "changed", encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match=r"changed: GPL-3.0.txt"):
        verify_frozen_qt_binding(executable, "linux")

    (internal / "PyQt6").mkdir()
    with pytest.raises(RuntimeError, match="PyQt6 is bundled"):
        verify_frozen_qt_binding(executable, "linux")
    with pytest.raises(RuntimeError, match="system web view"):
        verify_frozen_qt_binding(executable, "win32")


def test_frozen_linux_qt_binding_requires_licence_texts(tmp_path):
    executable = tmp_path / "bundle" / "CartoVox" / "CartoVox"
    (executable.parent / "_internal" / "PySide6").mkdir(parents=True)

    with pytest.raises(RuntimeError, match="licence texts"):
        verify_frozen_qt_binding(executable, "linux")


def test_frozen_app_collects_the_pdf_import_runtime():
    root = Path(__file__).resolve().parents[1]
    requirements = (root / "requirements.txt").read_text(encoding="utf-8")
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(
        encoding="utf-8")
    assert "pypdf>=6.20,<7" in requirements
    assert 'collect_submodules("pypdf")' in spec


def test_frozen_app_collects_the_lazily_imported_route_modules():
    """The server imports a route module on its first request
    (studio_routes/registry.py): a frozen build that only follows static
    imports shipped without studio_routes.read and never became ready."""
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(
        encoding="utf-8")
    registry = (root / "studio_routes" / "registry.py").read_text(
        encoding="utf-8")
    assert 'import_module(f"studio_routes.' in registry
    assert 'collect_submodules("studio_routes")' in spec


def test_frozen_app_bundles_the_usage_service_address_and_no_code_list():
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(
        encoding="utf-8"
    )
    # Where opt-in usage reports go once an author turns them on.
    assert '(str(STAGE / "desktop" / "usage_service.json"), "desktop")' in spec
    assert "delta_access" not in spec
    assert not (root / "desktop" / "delta_access").exists()


def test_a_release_build_knows_where_an_opted_in_report_goes():
    assert usage_service_url({}) == "https://cartovox.org"
    with pytest.raises(RuntimeError, match="https"):
        usage_service_url({"CARTOVOX_USAGE_SERVICE_URL": "http://usage.example"})
    assert usage_service_url(
        {"CARTOVOX_USAGE_SERVICE_URL": "https://usage.example/"}) == "https://usage.example"
    assert usage_service_url({"CARTOVOX_BUILD_WITHOUT_USAGE_SERVICE": "1"}) == ""


def test_frozen_app_is_compiled_from_the_staged_copy_and_ships_no_source():
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(
        encoding="utf-8"
    )
    assert 'pathex=[str(STAGE)]' in spec
    assert 'str(STAGE / "desktop" / "launcher.py")' in spec
    assert '(str(SOURCE_FACTS), "world")' in spec
    assert '(str(WEB_PACK), ".")' in spec
    for shipped_source in ('ROOT / "generate.py"', 'ROOT / "studio.py"',
                           '"world" / "*.py"', '(str(ROOT / "web"), "web")'):
        assert shipped_source not in spec


def _bundle(tmp_path):
    executable = tmp_path / "frozen" / "CartoVox" / "CartoVox.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"exe")
    return executable, executable.parent / "_internal"


def test_frozen_source_verification_refuses_any_shipped_source(tmp_path):
    executable, internal = _bundle(tmp_path)
    facts = tmp_path / "facts" / "source_facts.json"
    facts.parent.mkdir()
    facts.write_text('{"schema_version": 1}', encoding="utf-8")
    with pytest.raises(RuntimeError, match="missing world/source_facts.json"):
        verify_frozen_source_hidden(executable, facts)
    (internal / "world").mkdir(parents=True)
    (internal / "world" / "source_facts.json").write_bytes(facts.read_bytes())
    assert verify_frozen_source_hidden(executable, facts).name == "source_facts.json"
    (internal / "world" / "config.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="ships CartoVox source: world/config.py"):
        verify_frozen_source_hidden(executable, facts)


def test_frozen_web_verification_requires_the_sealed_pack(tmp_path):
    from desktop.build.web_pack import build_pack

    source_web = tmp_path / "source-web"
    (source_web / "vendor").mkdir(parents=True)
    (source_web / "index.html").write_text(
        "<!-- a note -->\n<title>CartoVox</title>\n", encoding="utf-8")
    (source_web / "app.js").write_text("// explains\nconst a = 1;\n", encoding="utf-8")
    (source_web / "vendor" / "three.min.js").write_text("three", encoding="utf-8")
    executable, internal = _bundle(tmp_path)
    with pytest.raises(RuntimeError, match="missing: web.pack"):
        verify_frozen_web_assets(executable, source_web)
    build_pack(source_web, internal / "web.pack")
    with pytest.raises(RuntimeError, match="missing: vendor/three.min.js"):
        verify_frozen_web_assets(executable, source_web)
    (internal / "web" / "vendor").mkdir(parents=True)
    (internal / "web" / "vendor" / "three.min.js").write_text("three", encoding="utf-8")
    assert verify_frozen_web_assets(executable, source_web) == internal / "web.pack"
    (internal / "web" / "app.js").write_text("// explains\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="readable outside the pack: app.js"):
        verify_frozen_web_assets(executable, source_web)


def test_frozen_runtime_smoke_verifies_local_asset_bytes_and_mime_types(
    tmp_path, monkeypatch
):
    source_web = tmp_path / "web"
    source_web.mkdir()
    payloads = {
        "": (
            b'<meta name="atlas-session-token" content="smoke-token">'
            b"<title>CartoVox</title>"
        ),
        "api/creation-checklist": json.dumps({
            "steps": [{"id": "physical"}],
            "preflight": {},
        }).encode("utf-8"),
        "api/world-canvas/detect-outline": json.dumps({
            "land_regions": 1, "width": 1024, "land_share": 0.25,
            "mask_data_url": "data:image/png;base64,fixture",
        }).encode("utf-8"),
        "api/legal": json.dumps({
            "document": "eula",
            "title": "End User License Agreement",
            "version": "1.0",
            "effective_date": "11 September 2026",
            "text": "End User License Agreement\n" + "terms " * 300,
        }).encode("utf-8"),
        "api/legal?document=eula": json.dumps({
            "document": "eula",
            "title": "End User License Agreement",
            "version": "1.0",
            "effective_date": "11 September 2026",
            "text": "End User License Agreement\n" + "terms " * 300,
        }).encode("utf-8"),
        "api/legal?document=third-party-notices": json.dumps({
            "document": "third-party-notices",
            "title": "Third-party notices",
            "version": "1.0",
            "effective_date": "11 September 2026",
            "text": "Third-party notices\n" + "notices " * 300,
        }).encode("utf-8"),
    }
    content_types = {
        "": "text/html; charset=utf-8",
        "api/creation-checklist": "application/json; charset=utf-8",
        "api/world-canvas/detect-outline": "application/json; charset=utf-8",
        "api/legal": "application/json; charset=utf-8",
        "api/legal?document=eula": "application/json; charset=utf-8",
        "api/legal?document=third-party-notices": "application/json; charset=utf-8",
    }
    # The licence endpoint reads from the checkout, not the dashboard folder.
    (tmp_path / "EULA.md").write_text(
        "# End User License Agreement\n", encoding="utf-8")
    for relative, content_type in RUNTIME_ASSETS.items():
        source = source_web / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        payloads[relative] = f"asset:{relative}".encode()
        content_types[relative] = content_type
        source.write_bytes(payloads[relative])

    class Response:
        def __init__(self, relative):
            self.relative = relative
            self.headers = {"Content-Type": content_types[relative]}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return payloads[self.relative]

    def fake_open(request, timeout):
        url = request.full_url if isinstance(request, Request) else request
        if isinstance(request, Request):
            assert timeout == 10
            if request.method == "POST":
                assert request.headers["X-atlas-session"] == "smoke-token"
            else:
                # GET /api/legal is a read; it carries no session header.
                assert request.method == "GET"
                assert "X-atlas-session" not in request.headers
        else:
            assert timeout == 5
        relative = url.removeprefix("http://127.0.0.1:9999/")
        if relative not in payloads:
            raise URLError(relative)
        return Response(relative)

    monkeypatch.setattr("desktop.build.smoke_frozen_app.urlopen", fake_open)
    verify_runtime_assets("http://127.0.0.1:9999", source_web)

    content_types["dashboard-shell.js"] = "text/plain"
    with pytest.raises(RuntimeError, match="Unexpected dashboard-shell.js"):
        verify_runtime_assets("http://127.0.0.1:9999", source_web)

    # A build that dropped the licence documents must fail the smoke test.
    content_types["dashboard-shell.js"] = "application/javascript; charset=utf-8"
    payloads["api/legal?document=eula"] = json.dumps(
        {"text": "too short"}).encode("utf-8")
    with pytest.raises(RuntimeError, match=r"served no EULA\.md"):
        verify_runtime_assets("http://127.0.0.1:9999", source_web)


def test_release_checksum_manifest_is_complete_sorted_and_verified(tmp_path):
    names = sorted(desktop_matrix_names())
    for index, name in enumerate(reversed(names)):
        (tmp_path / name).write_bytes(f"installer-{index}".encode())

    assets = release_assets(tmp_path)
    require_matrix(assets)
    manifest = write_manifest(tmp_path, assets)
    entries = verify_manifest(tmp_path, assets)

    assert list(entries) == names
    assert list(parse_manifest(manifest)) == names


def test_installers_are_named_for_the_release_not_its_number():
    """People see the release name: CartoVox-1.0-… for the first stable
    release, CartoVox-1.0.1-… for its patches. Delta-era numbers keep the
    numbered form."""
    stem = "-".join(RELEASE_NAME.split())
    assert stem.startswith("CartoVox-") and installer_stem() == stem
    names = desktop_matrix_names() | {portable_linux_name()}
    assert all(name.startswith(stem + "-") for name in names), names
    assert installer_stem("1.0.0") == "CartoVox-1.0"
    assert installer_stem("1.0.1") == "CartoVox-1.0.1"
    assert installer_stem("0.9.2") == "CartoVox-0.9.2"


def test_release_matrix_includes_both_macos_installers_from_1_1_1():
    names = desktop_matrix_names()

    assert f"{installer_stem()}-macOS-arm64.dmg" in names
    assert f"{installer_stem()}-macOS-x64.dmg" in names
    assert "CartoVox-1.1-macOS-x64.dmg" not in desktop_matrix_names("1.1")
    assert f"{installer_stem()}-Windows-Setup.exe" in names
    assert f"{installer_stem()}-Linux-x64.deb" in names


def test_release_checksum_manifest_rejects_missing_stale_and_changed_assets(tmp_path):
    names = sorted(desktop_matrix_names())
    for name in names:
        (tmp_path / name).write_bytes(name.encode())
    assets = release_assets(tmp_path)
    manifest = write_manifest(tmp_path, assets)

    (tmp_path / names[0]).write_bytes(b"tampered")
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        verify_manifest(tmp_path, assets)

    (tmp_path / names[0]).write_bytes(names[0].encode())
    lines = manifest.read_text(encoding="utf-8").splitlines()
    manifest.write_text("\n".join(lines[1:]) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="unlisted"):
        verify_manifest(tmp_path, assets)

    manifest.write_text("\n".join(lines) + "\n" + lines[0] + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Duplicate"):
        verify_manifest(tmp_path, assets)

    manifest.write_text(f"{'0' * 64}  ..\\installer.exe\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Unsafe checksum filename"):
        verify_manifest(tmp_path, assets)


def test_release_checksum_matrix_requires_every_native_and_portable_asset(tmp_path):
    for name in desktop_matrix_names():
        (tmp_path / name).write_bytes(name.encode())
    assets = release_assets(tmp_path)
    require_matrix(assets)
    with pytest.raises(RuntimeError, match="portable"):
        require_matrix(assets, portable=True)

    portable = tmp_path / portable_linux_name()
    portable.write_bytes(b"portable")
    require_matrix(release_assets(tmp_path), portable=True)


def test_building_an_installer_verifies_the_artifact_it_just_built(monkeypatch):
    """The build path ends by opening what it produced.

    It did not, for as long as the hosted workflow existed: `build.py` froze
    and packaged, and everything that then installed the package, started it
    and took it off again lived in a YAML file nothing else called. Deleting
    that file left a build that handed a tester the first copy anybody had
    opened. So the last thing `--installer` does is verify, and this asserts
    it by running `main` with the build and the verification faked out and
    reading back what was handed to which.
    """
    built = Path("desktop/dist/installers/CartoVox-9.9.9-Test.dmg")
    verified = []
    with monkeypatch.context() as patch:
        patch.setattr(desktop_build, "installer", lambda: built)
        patch.setattr(desktop_build, "verify_installer_artifact", verified.append)
        patch.setattr(
            desktop_build, "freeze", lambda: pytest.fail("--skip-freeze froze"))
        assert desktop_build.main(["--installer", "--skip-freeze"]) == 0
    assert verified == [built], (
        "the installer was built and then handed to nobody to check")

    # ...and the hand-off reaches the real verification, or the assertion
    # above only proves that a function with the right name exists.
    reached = []
    monkeypatch.setattr(
        verify_installer,
        "verify_installer",
        lambda artifact, **options: reached.append((artifact, options)),
    )
    desktop_build.verify_installer_artifact(built)
    assert reached == [(
        built,
        {"report_path": verify_installer.verification_report_path(built)},
    )]


def test_installer_verification_report_binds_artifact_source_and_build(
    tmp_path, monkeypatch
):
    report, _shell = verification_run("linux", tmp_path, monkeypatch)
    source = {
        "commit": "a" * 40,
        "tree": "b" * 40,
        "branch": "main",
        "dirty": False,
        "changes": [],
        "upstream": "origin/main",
        "upstream_commit": "a" * 40,
        "tag": f"v{APP_VERSION}",
        "tag_commit": "a" * 40,
        "tag_object_type": "tag",
    }
    destination = tmp_path / "artifact-verification.json"

    verify_installer.write_verification_report(
        report, destination, source=source)

    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert payload["passed"] is True
    assert payload["source"] == source
    assert payload["artifact"]["name"] == report.artifact.name
    assert payload["artifact"]["bytes"] == report.artifact.stat().st_size
    assert len(payload["artifact"]["sha256"]) == 64
    assert payload["build_record"]["application"]["version"] == APP_VERSION
    assert payload["verification"]["checks"] == report.checks


def test_installer_report_uses_bundled_source_when_verifier_has_no_git(
    tmp_path, monkeypatch
):
    report, _shell = verification_run("portable", tmp_path, monkeypatch)
    report.build_record["source"] = {
        "commit": "a" * 40,
        "tree": "b" * 40,
        "dirty": False,
    }
    monkeypatch.setattr(
        verify_installer,
        "source_snapshot",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            verify_installer.EvidenceError("git is unavailable")),
    )
    destination = tmp_path / "portable-verification.json"

    verify_installer.write_verification_report(report, destination)

    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert payload["source"]["commit"] == report.build_record["source"]["commit"]
    assert payload["source"]["tree"] == report.build_record["source"]["tree"]
    assert payload["source"]["dirty"] == report.build_record["source"]["dirty"]


def test_failed_reverification_removes_an_older_passing_report(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "CartoVox-test.deb"
    artifact.write_bytes(b"candidate")
    destination = verify_installer.verification_report_path(artifact)
    destination.write_text('{"passed": true}\n', encoding="utf-8")
    monkeypatch.setattr(verify_installer.sys, "platform", "linux")
    monkeypatch.setattr(
        verify_installer,
        "verify_linux_package",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            VerificationError("native check failed")),
    )

    with pytest.raises(VerificationError, match="native check failed"):
        verify_installer.verify_installer(
            artifact,
            scratch=tmp_path / "scratch",
            report_path=destination,
        )

    assert not destination.exists()


def test_verifying_the_linux_package_checks_what_a_user_installs(
    tmp_path, monkeypatch
):
    """The Linux half of the deleted `Validate Linux artifacts` step.

    The package's own metadata, the pinned interpreter, the menu entry, and
    the thing that had actually broken Linux builds before: Qt's XCB plugin
    arriving without the shared libraries it asks of the host.
    """
    report, shell = verification_run("linux", tmp_path, monkeypatch)

    fields = [command[-1] for command in shell.ran("--field")]
    assert fields == ["Package", "Version", "Architecture"], (
        "the package was not asked what it claims to be")

    (extracted,) = shell.ran("--extract")
    assert Path(extracted[-1]).is_dir(), "nothing was unpacked to look inside"

    assert shell.ran("libqxcb.so"), "Qt's platform plugin was never resolved"
    assert shell.ran("desktop-file-validate"), "the menu entry was not validated"
    assert any("libpython3.14.so.1.0" in check for check in report.checks), (
        "the package was not held to the pinned CPython")

    # The application is verified by still being there when the clock runs
    # out; an application that closes itself is the failure being caught.
    # Once on the software path and once on the system's own OpenGL.
    software, system_graphics = shell.ran("xvfb-run")
    for startup in (software, system_graphics):
        assert startup[0] == "timeout" and startup[-1].endswith("CartoVox")
    assert any("from the system, not the build host" in check
               for check in report.checks)
    assert any("on the system's OpenGL, held its window open" in check
               for check in report.checks)


def test_a_linux_package_that_cannot_start_on_a_clean_desktop_is_refused(
    tmp_path, monkeypatch
):
    """Two ways a `.deb` installs cleanly and then never opens a window."""
    with pytest.raises(VerificationError, match="resolve every library"):
        verification_run(
            "linux", tmp_path / "missing-library", monkeypatch,
            ldd_output="\tlibxcb-cursor.so.0 => not found\n")

    with pytest.raises(VerificationError, match="exited before its window"):
        verification_run(
            "linux", tmp_path / "closes-itself", monkeypatch, startup_status=0)


def test_a_package_built_for_another_version_is_refused(tmp_path, monkeypatch):
    """A stale `.deb` beside a fresh one is how the wrong build ships."""
    with pytest.raises(VerificationError, match="declares Version"):
        verification_run(
            "linux", tmp_path, monkeypatch,
            package_fields={"Package": "cartovox", "Version": "0.0.1",
                            "Architecture": linux_architecture_tags()[1]})


def test_the_portable_bundle_is_held_to_its_advertised_glibc_ceiling(
    tmp_path, monkeypatch
):
    """The bundle exists for hosts too old for the `.deb`; its ceiling is the
    whole point of it, and it ships a runtime check its users can run."""
    _report, shell = verification_run("portable", tmp_path, monkeypatch)

    (compatibility,) = shell.ran("verify_linux_compat.py")
    assert compatibility[compatibility.index("--max-glibc") + 1] == "2.34"
    assert Path(compatibility[2]).name == APP_DISPLAY_NAME, (
        "the ceiling was checked against the build tree, not the archive")
    assert shell.ran("check-runtime.sh"), "the shipped runtime check never ran"
    assert shell.ran("smoke_frozen_app.py")

    software, system_graphics = shell.ran("run-cartovox")
    assert software[0] == "timeout" and system_graphics[0] == "timeout"


def test_an_artifact_that_bundles_the_system_graphics_stack_is_refused(
    tmp_path, monkeypatch
):
    """The Delta V7 failure, caught before a tester unpacks it."""
    def bundle_libstdcxx(directory):
        (installed_root(directory) / "libstdc++.so.6").write_bytes(b"gcc 8")

    for kind in ("linux", "portable"):
        with pytest.raises(VerificationError, match="libstdc"):
            verification_run(kind, tmp_path / kind, monkeypatch,
                             damage=bundle_libstdcxx)


def test_a_startup_whose_graphics_stack_failed_is_refused(tmp_path, monkeypatch):
    """Chromium falls back to software and keeps the window up when EGL
    fails, so holding the window open is not enough on the system's GL."""
    for kind in ("linux", "portable"):
        with pytest.raises(VerificationError, match="EGL not available"):
            verification_run(
                kind, tmp_path / kind, monkeypatch,
                startup_output=(
                    "qt.qpa.wayland: EGL not available\n"
                    "Fontconfig error: \"/etc/fonts/conf.d/48-guessfamily.conf\", "
                    "line 4: invalid attribute 'xsi:nil'\n"))


def test_an_artifact_that_dropped_a_bundled_file_is_refused(tmp_path, monkeypatch):
    """Every artifact carries the same payload, so every artifact loses it
    the same way: a font, a vendored library, or the licence itself."""
    def drop(relative):
        def damage(directory):
            (installed_root(directory) / relative).unlink()
        return damage

    for kind in ("macos", "windows", "linux", "portable"):
        with pytest.raises(VerificationError, match="missing bundled fonts"):
            verification_run(kind, tmp_path / f"{kind}-font", monkeypatch,
                             damage=drop("web/vendor/fonts/Archivo-Variable.ttf"))

    with pytest.raises(VerificationError, match="vendored runtime"):
        verification_run("windows", tmp_path / "viewer", monkeypatch,
                         damage=drop("web/vendor/three.min.js"))
    with pytest.raises(VerificationError, match="licence"):
        verification_run("macos", tmp_path / "licence", monkeypatch,
                         damage=drop("EULA.md"))
    with pytest.raises(VerificationError, match="cryptography's LICENSE.BSD"):
        verification_run("portable", tmp_path / "update-licence", monkeypatch,
                         damage=drop("cryptography-50.0.2.dist-info/licenses/LICENSE.BSD"))
    with pytest.raises(VerificationError, match="build-record.json"):
        verification_run("linux", tmp_path / "provenance", monkeypatch,
                         damage=drop("build-provenance/build-record.json"))


def test_every_font_the_checkout_ships_is_required_of_every_artifact():
    """The list above is written out, so it can fall behind the checkout.

    A typeface added to `web/vendor/fonts` and not added there would ship
    unchecked, and the first person to notice would be an author whose map
    labels came out in a substitute font.
    """
    shipped = {
        path.name for path in (ROOT / "web" / "vendor" / "fonts").iterdir()
        if path.is_file() and path.suffix in {".ttf", ".otf", ".woff2", ".txt"}
    }
    assert set(BUNDLED_FONTS) == shipped


def test_a_signed_macos_build_must_carry_a_stapled_ticket(tmp_path, monkeypatch):
    """Signing and notarizing are separate; only one of them is visible.

    A signed DMG that never cleared Apple installs for the person who built
    it and is refused on every other Mac. The identity `build.py` signs with
    is what decides whether the ticket is required, so a build cannot be
    signed and unchecked at the same time.
    """
    monkeypatch.delenv("ATLAS_MACOS_CODESIGN_IDENTITY", raising=False)
    report, shell = verification_run("macos", tmp_path / "alpha", monkeypatch)
    assert not shell.ran("stapler")
    assert any("unsigned" in note for note in report.notes), (
        "an unverifiable build passed without saying so")

    monkeypatch.setenv("ATLAS_MACOS_CODESIGN_IDENTITY", "Developer ID: CartoVox")
    _report, shell = verification_run("macos", tmp_path / "signed", monkeypatch)
    (staple,) = shell.ran("stapler")
    assert staple[:3] == ["xcrun", "stapler", "validate"]


def test_bundled_dependencies_import_without_changing_the_application(tmp_path):
    import ast
    import hashlib
    import subprocess
    import sys

    spec = ROOT / "desktop" / "build" / "cartovox.spec"
    analysis = next(node for node in ast.walk(ast.parse(spec.read_text()))
                    if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name) and node.func.id == "Analysis")
    hooks = next(keyword.value for keyword in analysis.keywords
                 if keyword.arg == "runtime_hooks")
    paths = eval(compile(ast.Expression(hooks), str(spec), "eval"),
                 {"__builtins__": {"str": str}, "ROOT": ROOT,
                  "DESKTOP": ROOT / "desktop"})
    dependency = tmp_path / "dependency_probe.py"
    dependency.write_text("answer = 42\n")
    before = {str(path.relative_to(tmp_path)): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in tmp_path.rglob("*") if path.is_file()}
    # Frozen Python starts independently of the builder's bytecode setting.
    # Exercise an ordinary dependency kept as source beside the frozen runtime.
    code = """import json, runpy, sys
sys.dont_write_bytecode = False
for hook in json.loads(sys.argv[1]):
    runpy.run_path(hook)
sys.path.insert(0, sys.argv[2])
import dependency_probe
assert dependency_probe.answer == 42
"""
    subprocess.run([sys.executable, "-c", code, json.dumps(paths), str(tmp_path)],
                   check=True)
    after = {str(path.relative_to(tmp_path)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in tmp_path.rglob("*") if path.is_file()}
    assert after == before, "importing a bundled dependency changed the signed application"


def test_macos_verification_rejects_a_bundle_changed_by_runtime_smoke(tmp_path, monkeypatch):
    from installer_fixtures import FakeShell

    original = FakeShell._respond

    def respond(shell, words):
        if "smoke_frozen_app.py" in " ".join(words):
            executable = Path(words[words.index("--executable") + 1])
            cache = executable.parents[2] / "Contents" / "Resources" / "dependency" / "__pycache__"
            cache.mkdir(parents=True)
            (cache / "dependency.pyc").write_bytes(b"unexpected Python cache")
        if words[0] == "codesign":
            if list(Path(words[-1]).rglob("*.pyc")):
                return 1, "a sealed resource was added during runtime smoke\n"
        return original(shell, words)

    monkeypatch.setattr(FakeShell, "_respond", respond)
    with pytest.raises(VerificationError, match="codesign failed"):
        verification_run("macos", tmp_path, monkeypatch)


def test_a_machine_missing_a_tool_fails_rather_than_skipping_the_check(
    tmp_path, monkeypatch
):
    """The failure this whole file exists to prevent, in miniature.

    A verification that shrugs at a missing `xvfb-run` and reports success is
    worse than no verification: it is the suite going green by running less
    of itself, wearing the word "verified".
    """
    monkeypatch.setattr(
        verify_installer.shutil, "which",
        lambda name: None if name == "desktop-file-validate" else f"/usr/bin/{name}")
    with pytest.raises(VerificationError, match="desktop-file-validate"):
        verify_installer.verify_linux_package(
            tmp_path / "package.deb", scratch=tmp_path / "scratch")


def test_publishing_still_requires_notes_written_for_this_exact_version(
    tmp_path, monkeypatch
):
    """What the deleted publish job guarded, where it lives now.

    The workflow read `.github/release-notes/${TAG}.txt` and refused to
    publish without it. `release_orchestrator` owns that now -- along with
    the complete-matrix checksum requirement exercised above by
    `require_matrix` -- so the contract is asserted against the orchestrator
    rather than against a file that no longer exists.
    """
    monkeypatch.setattr(release_orchestrator, "ROOT", tmp_path)
    notes = tmp_path / ".github" / "release-notes"
    notes.mkdir(parents=True)
    context = SimpleNamespace(tag="v9.9.9", version="9.9.9")

    with pytest.raises(release_orchestrator.ReleaseError, match="missing"):
        release_orchestrator.release_notes_source(context)

    (notes / "v9.9.9.txt").write_text("CartoVox 9.9.8 — last release\n")
    with pytest.raises(release_orchestrator.ReleaseError, match="first release-notes"):
        release_orchestrator.release_notes_source(context)

    (notes / "v9.9.9.txt").write_text("CartoVox 9.9.9 — this release\n")
    assert release_orchestrator.release_notes_source(context).name == "v9.9.9.txt"


def test_frozen_licence_document_verification_catches_a_missing_agreement(tmp_path):
    """A build without its terms cannot show a tester what they accepted."""
    source = tmp_path / "source"
    source.mkdir()
    (source / "EULA.md").write_text("terms\n", encoding="utf-8")
    (source / "THIRD-PARTY-NOTICES.md").write_text("notices\n", encoding="utf-8")

    executable = tmp_path / "CartoVox" / "CartoVox.exe"
    executable.parent.mkdir()
    executable.write_bytes(b"exe")
    internal = executable.parent / "_internal"
    internal.mkdir()
    for name in ("EULA.md", "THIRD-PARTY-NOTICES.md"):
        (internal / name).write_bytes((source / name).read_bytes())

    assert verify_frozen_licence_documents(executable, source) == internal

    (internal / "EULA.md").unlink()
    with pytest.raises(RuntimeError, match="missing: EULA.md"):
        verify_frozen_licence_documents(executable, source)

    (internal / "EULA.md").write_text("different terms\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed: EULA.md"):
        verify_frozen_licence_documents(executable, source)


def test_the_frozen_build_actually_bundles_the_licence_documents():
    """The spec has to copy both files where `resource_path` looks for them."""
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(
        encoding="utf-8")
    assert 'str(ROOT / "EULA.md"), "."' in spec
    assert 'str(ROOT / "THIRD-PARTY-NOTICES.md"), "."' in spec


def test_the_windows_installer_refuses_to_build_without_licence_terms(
    tmp_path, monkeypatch
):
    """NSIS needs a plain-text licence page; generating it must not be silent."""
    monkeypatch.setattr(desktop_build, "BUILD_ROOT", tmp_path / "build")
    generated = windows_license_text()
    assert generated.is_file()
    text = generated.read_text(encoding="utf-8")
    assert "End User License Agreement" in text
    # Plain text for the installer page: no markdown emphasis, no heading hashes.
    assert "**" not in text
    assert not any(line.startswith("#") for line in text.splitlines())

    monkeypatch.setattr(desktop_build, "read_document", lambda _name: None)
    with pytest.raises(RuntimeError, match="refusing to build"):
        windows_license_text()


def test_the_windows_installer_shows_the_licence_before_it_installs():
    root = Path(__file__).resolve().parents[1]
    nsi = (root / "desktop" / "installer" / "windows"
           / "cartovox.nsi").read_text(encoding="utf-8")
    assert '!insertmacro MUI_PAGE_LICENSE "${LICENSE_FILE}"' in nsi
    # It must come after the welcome page and before the user picks a folder.
    assert (nsi.index("MUI_PAGE_WELCOME")
            < nsi.index("MUI_PAGE_LICENSE")
            < nsi.index("MUI_PAGE_DIRECTORY"))
    assert "!define MUI_PAGE_CUSTOMFUNCTION_LEAVE LicencePageLeave" in nsi
    assert nsi.index("MUI_PAGE_CUSTOMFUNCTION_LEAVE LicencePageLeave") < nsi.index("MUI_PAGE_LICENSE")
    assert "StrCpy $LicenceAccepted 1" in nsi.split("Function LicencePageLeave")[1].split("FunctionEnd")[0]
    assert "StrCpy $LicenceAccepted 0" in nsi.split("Function .onInit")[1].split("FunctionEnd")[0]
    assert nsi.index("StrCmp $LicenceAccepted 1 0 licence_recorded") < nsi.index('"AcceptedEulaVersion"')
    for field in ("AcceptedEulaDirectory", "AcceptedEulaSha256", "AcceptedEulaVersion"):
        assert f'WriteRegStr SHCTX "Software\\CartoVox" "{field}"' in nsi
    assert "This build is missing its licence documents" in nsi
    # PyInstaller 6 places data files under _internal; a check at the install
    # root would abort every Windows install with that message.
    assert r'IfFileExists "$INSTDIR\_internal\EULA.md"' in nsi
    assert r'IfFileExists "$INSTDIR\_internal\THIRD-PARTY-NOTICES.md"' in nsi
    assert r'IfFileExists "$INSTDIR\EULA.md"' not in nsi


def test_the_debian_package_ships_the_copyright_file():
    """Debian Policy requires /usr/share/doc/<pkg>/copyright; nothing shipped one."""
    root = Path(__file__).resolve().parents[1]
    build = (root / "desktop" / "build" / "build.py").read_text(encoding="utf-8")
    assert '"usr" / "share" / "doc" / "cartovox"' in build
    assert 'LINUX_INSTALLER / "copyright"' in build
    copyright_text = (root / "desktop" / "installer" / "linux"
                      / "copyright").read_text(encoding="utf-8")
    assert copyright_text.startswith("Format: https://www.debian.org/doc/")
    assert "License: Proprietary" in copyright_text
    assert "LGPL-3.0-only" in copyright_text
    assert "PySide6" in copyright_text
    assert "PyQt6" not in copyright_text
    assert "replaceable" in copyright_text
    assert "https://github.com/CartoVox/Cartovox" in copyright_text


def _thin_macho(minos: tuple[int, int, int], *, legacy: bool = False) -> bytes:
    """A minimal 64-bit Mach-O header carrying one version load command."""
    import struct
    encoded = (minos[0] << 16) | (minos[1] << 8) | minos[2]
    if legacy:   # LC_VERSION_MIN_MACOSX: version, sdk
        command = struct.pack("<IIII", 0x24, 16, encoded, encoded)
    else:        # LC_BUILD_VERSION: platform 1 is macOS; minos, sdk, ntools
        command = struct.pack("<IIIIII", 0x32, 24, 1, encoded, encoded, 0)
    header = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 6, 1,
                         len(command), 0, 0)
    return header + command


def test_intel_bundle_rejects_an_arm_only_extension(tmp_path):
    import struct
    from desktop.build.build import verify_macos_architecture
    app = tmp_path / "CartoVox.app"
    root = app / "Contents" / "MacOS"
    root.mkdir(parents=True)
    arm = _thin_macho((14, 0, 0))
    executable = root / "CartoVox"
    executable.write_bytes(arm[:4] + struct.pack("<I", 0x01000007) + arm[8:])
    verify_macos_architecture(app, "x64")
    (root / "extension.so").write_bytes(arm)
    with pytest.raises(RuntimeError, match="extension.so has no x64"):
        verify_macos_architecture(app, "x64")


def _fake_bundle(tmp_path, declared, libraries):
    import plistlib
    app = tmp_path / "CartoVox.app"
    contents = app / "Contents"
    (contents / "Frameworks").mkdir(parents=True)
    plist = {"CFBundleName": "CartoVox"}
    if declared is not None:
        plist["LSMinimumSystemVersion"] = declared
    (contents / "Info.plist").write_bytes(plistlib.dumps(plist))
    for name, content in libraries.items():
        (contents / "Frameworks" / name).write_bytes(content)
    return app


def test_the_mach_o_reader_finds_the_minimum_every_way_a_library_declares_it(tmp_path):
    import struct
    from desktop.build.build import macho_macos_minimum
    modern = tmp_path / "modern.so"
    modern.write_bytes(_thin_macho((14, 0, 0)))
    legacy = tmp_path / "legacy.dylib"
    legacy.write_bytes(_thin_macho((10, 13, 0), legacy=True))
    # A universal binary: the highest slice decides.
    slices = [_thin_macho((11, 0, 0)), _thin_macho((13, 3, 0))]
    offsets, cursor = [], 4096
    for piece in slices:
        offsets.append(cursor)
        cursor += 4096
    fat = bytearray(struct.pack(">II", 0xCAFEBABE, len(slices)))
    for piece, offset in zip(slices, offsets):
        fat += struct.pack(">iiIII", 0x0100000C, 0, offset, len(piece), 12)
    fat += b"\0" * (offsets[0] - len(fat))
    for piece, offset in zip(slices, offsets):
        fat[offset:offset] = b""
        fat += piece + b"\0" * (4096 - len(piece))
    universal = tmp_path / "universal"
    universal.write_bytes(bytes(fat))
    text = tmp_path / "notes.txt"
    text.write_text("not a library", encoding="utf-8")
    assert macho_macos_minimum(modern) == (14, 0, 0)
    assert macho_macos_minimum(legacy) == (10, 13, 0)
    assert macho_macos_minimum(universal) == (13, 3, 0)
    assert macho_macos_minimum(text) is None


def test_the_bundle_floor_must_cover_every_library_it_carries(tmp_path):
    from desktop.build.build import verify_frozen_macos_floor
    from desktop.version import MACOS_MINIMUM_VERSION
    fine = _fake_bundle(tmp_path / "fine", MACOS_MINIMUM_VERSION, {
        "app.so": _thin_macho((11, 0, 0)),
        "numpy.so": _thin_macho((14, 0, 0))})
    assert verify_frozen_macos_floor(fine) == (14, 0, 0)

    # 0.8.3 to 0.9.1: no floor at all, so an old Mac opened the app and the
    # server worker died on `import numpy`.
    missing = _fake_bundle(tmp_path / "missing", None, {"numpy.so": _thin_macho((14, 0, 0))})
    with pytest.raises(RuntimeError, match="declares no LSMinimumSystemVersion"):
        verify_frozen_macos_floor(missing)

    # A dependency update that raises the floor fails the build by name.
    raised = _fake_bundle(tmp_path / "raised", MACOS_MINIMUM_VERSION, {
        "numpy.so": _thin_macho((15, 0, 0))})
    with pytest.raises(RuntimeError, match=r"numpy\.so needs macOS 15\.0"):
        verify_frozen_macos_floor(raised)


def test_the_spec_declares_the_floor_from_the_version_source():
    spec = (ROOT / "desktop" / "build" / "cartovox.spec").read_text(encoding="utf-8")
    assert '"LSMinimumSystemVersion": MACOS_MINIMUM_VERSION' in spec
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    from desktop.version import MACOS_MINIMUM_VERSION
    major = MACOS_MINIMUM_VERSION.split(".")[0]
    assert f"macOS {major} or later" in readme


def test_linux_package_counts_a_symlinked_library_once(tmp_path, monkeypatch):
    # PyInstaller links Qt libraries in _internal to their copies under
    # PySide6/Qt/lib. Following the links declared 1.34 GB for 0.9.1's
    # 854 MB install.
    source = tmp_path / APP_DISPLAY_NAME
    (source / "_internal" / "lib").mkdir(parents=True)
    executable = source / APP_DISPLAY_NAME
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    executable.chmod(0o755)
    library = source / "_internal" / "lib" / "libQt6Core.so.6"
    library.write_bytes(b"q" * 4 * 1024 * 1024)
    (source / "_internal" / "libQt6Core.so.6").symlink_to("lib/libQt6Core.so.6")
    monkeypatch.setattr(desktop_build, "BUILD_ROOT", tmp_path / "build")

    staging = stage_linux_package(source, tmp_path / "package", "amd64")

    control = (staging / "DEBIAN" / "control").read_text(encoding="utf-8")
    declared = int(next(line.split(":", 1)[1] for line in control.splitlines()
                        if line.startswith("Installed-Size:")))
    library_kib = 4 * 1024
    # The library once, plus the launcher, icon and licence: well short of
    # the second 4 MiB a followed link would add.
    assert library_kib <= declared < library_kib + 1024


@pytest.mark.skipif(sys.platform != "darwin" or shutil.which("cc") is None,
                    reason="compiles the macOS transport kernel")
def test_the_transport_kernel_is_built_for_the_declared_macos_floor(tmp_path, monkeypatch):
    # Without an explicit -mmacosx-version-min the library declares the build
    # host's own macOS, and verify_frozen_macos_floor rejects the whole bundle.
    from desktop.version import MACOS_MINIMUM_VERSION
    native = tmp_path / "native" / "atlas_transport"
    native.mkdir(parents=True)
    for name in ("atlas_transport.c", "atlas_hydrology.c"):
        shutil.copy2(ROOT / "native" / "atlas_transport" / name, native)
    monkeypatch.setattr(desktop_build, "ROOT", tmp_path)

    library = desktop_build.build_transport_kernel()

    assert library == native / "libcartovox_transport.dylib"
    assert desktop_build.macho_macos_minimum(library) == desktop_build._version_tuple(
        MACOS_MINIMUM_VERSION)


def _kernel_checkout(tmp_path, monkeypatch):
    """A checkout holding only the kernel source, as build_transport_kernel sees it."""
    native = tmp_path / "native" / "atlas_transport"
    native.mkdir(parents=True)
    for name in ("atlas_transport.c", "atlas_hydrology.c"):
        shutil.copy2(ROOT / "native" / "atlas_transport" / name, native)
    monkeypatch.setattr(desktop_build, "ROOT", tmp_path)
    return native


def _setuptools_distutils(monkeypatch, new_compiler):
    """Stand in for the distutils that importing setuptools provides.

    setuptools reaches the release venv as a build tool from the lock (with
    PyInstaller); the gate's interpreter holds only the app's libraries and
    the test tools (run_local_ci.library_drift), so it cannot be imported
    here. These are exactly the names the Windows build imports from it.
    """
    from types import ModuleType
    distutils, ccompiler, errors = (ModuleType(name) for name in (
        "distutils", "distutils.ccompiler", "distutils.errors"))
    ccompiler.new_compiler = new_compiler
    errors.CCompilerError = type("CCompilerError", (Exception,), {})
    errors.DistutilsError = type("DistutilsError", (Exception,), {})
    distutils.ccompiler, distutils.errors = ccompiler, errors
    for name, module in (("setuptools", ModuleType("setuptools")), ("distutils", distutils),
                         ("distutils.ccompiler", ccompiler), ("distutils.errors", errors)):
        monkeypatch.setitem(sys.modules, name, module)


def test_the_windows_kernel_is_built_with_the_msvc_setuptools_finds(tmp_path, monkeypatch):
    """An ordinary PowerShell has no cl on PATH; the allocator's discovery does."""
    from world import transport_kernel
    _kernel_checkout(tmp_path, monkeypatch)
    out = tmp_path / "out"
    seen = {}

    class FakeMSVC:
        force = False

        def initialize(self):
            seen["initialized"] = True

        def compile(self, sources, output_dir=None, extra_preargs=None):
            seen["compile"] = (sources, output_dir, list(extra_preargs or []))
            obj = Path(output_dir) / "atlas_transport.obj"
            obj.write_bytes(b"object")
            return [str(obj)]

        def link_shared_object(self, objects, output, extra_postargs=None):
            seen["link"] = (objects, output, list(extra_postargs or []), self.force)
            Path(output).write_bytes(b"MZ kernel")

    _setuptools_distutils(monkeypatch,
                          lambda compiler=None: FakeMSVC() if compiler == "msvc" else None)
    monkeypatch.setattr(desktop_build, "sys", SimpleNamespace(platform="win32", executable=sys.executable))
    monkeypatch.setattr(transport_kernel, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(desktop_build, "_check_transport_kernel",
                        lambda library: {"ok": True, "threads": 4})
    monkeypatch.setattr(desktop_build.shutil, "which", lambda name: pytest.fail(f"looked for {name} on PATH"))

    library = desktop_build.build_transport_kernel(out)

    assert library == out / "cartovox_transport.dll" and library.read_bytes() == b"MZ kernel"
    sources, scratch, flags = seen["compile"]
    assert sources == [str(tmp_path / "native" / "atlas_transport" / name)
                       for name in ("atlas_transport.c", "atlas_hydrology.c")]
    assert "/fp:precise" in flags
    objects, output, link_flags, forced = seen["link"]
    assert output == str(library) and forced
    implib = next(flag for flag in link_flags if flag.startswith("/IMPLIB:"))
    # The object, import library and .exp live and die in a temporary folder:
    # nothing but the DLL lands in the checkout, so the build stays clean.
    assert Path(implib[len("/IMPLIB:"):]).parent == Path(scratch)
    assert not Path(scratch).exists()
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == [
        "atlas_hydrology.c", "atlas_transport.c", "cartovox_transport.dll"]


def test_the_kernel_source_exports_every_entry_point_on_windows():
    source = (ROOT / "native" / "atlas_transport" / "atlas_transport.c").read_text()
    assert "#define CVX_EXPORT __declspec(dllexport)" in source
    for entry in ("int cvx_transport_parallel(void)", "int cvx_transport_max_threads(void)",
                  "int cvx_transport_max_tracers(void)", "int cvx_transport_flow_index_bytes(void)",
                  "int cvx_substeps_packed_threads(",
                  "int cvx_gather_packed_threads(", "int cvx_scatter_packed_threads(",
                  "int cvx_exchange_offset_threads(", "int cvx_river_version(void)",
                  "int64_t cvx_river_climbs(", "int64_t cvx_river_climbing_cells(",
                  "int cvx_river_room(", "int cvx_river_catmull(", "int64_t cvx_river_floodplain(",
                  "int cvx_river_meander(", "int cvx_river_let_out(", "int cvx_grid_version(void)",
                  "int cvx_noise_threads(", "int cvx_smooth_threads(",
                  "int cvx_along_wind_threads(", "int cvx_bilinear_threads(",
                  "double cvx_numpy_sum_check(", "double cvx_area_total(",
                  "int cvx_flood_version(void)", "int cvx_priority_flood(",
                  "int cvx_hierarchy(", "void cvx_hierarchy_free(", "int cvx_native_flats(",
                  "int cvx_distance_envelope(", "int cvx_rain_version(void)",
                  "double cvx_rain_lift(", "double cvx_rain_fall(", "void cvx_rain_return(",
                  "double cvx_rain_sum(", "int cvx_rain_any(", "int cvx_route_version(void)",
                  "int cvx_route_spread(", "int cvx_route_sailing(",
                  "int cvx_ground_version(void)", "int cvx_ground_nearest_columns(",
                  "int cvx_ground_seed_dot(", "int cvx_ground_bilinear(", "int cvx_ground_carry(",
                  "int cvx_ground_min_roots(", "int64_t cvx_ground_water_bodies(",
                  "int64_t cvx_ground_layers(", "int cvx_ground_biome_smooth(",
                  "int cvx_plate_version(void)", "int cvx_plate_tint(", "int cvx_plate_over(",
                  "int cvx_plate_box_pass(", "int cvx_plate_distance(", "int cvx_plate_rays(",
                  "int cvx_tile_version(void)", "int cvx_tile_closeness(", "int cvx_tile_hypots(",
                  "int cvx_tile_bilinear(", "int cvx_tile_bilinear_apart(",
                  "int cvx_tile_fbm_octave(", "int cvx_tile_room_exponent(",
                  "int cvx_tile_room_out(", "int cvx_tile_room_mean(",
                  "void cvx_tile_accumulate_kept("):
        assert f"CVX_EXPORT {entry}" in source
    # Win32 threads on Windows, pthreads elsewhere; never OpenMP, which
    # Apple's clang does not ship.
    assert "CreateThread(" in source and "pthread_create(" in source
    assert "omp.h" not in source and "#pragma omp" not in source


def test_every_entry_point_a_kernel_wrapper_calls_is_exported():
    import re
    source = (ROOT / "native" / "atlas_transport" / "atlas_transport.c").read_text()
    exported = set(re.findall(r"CVX_EXPORT\s+[\w\s*]+?\b(cvx_\w+)\s*\(", source))
    wrappers = ["flood_kernel", "grid_kernel", "ground_kernel", "name_kernel", "plate_kernel",
                "rain_kernel", "river_kernel", "route_kernel", "tile_kernel", "transport_kernel"]
    called = set()
    for name in wrappers:
        text = (ROOT / "world" / f"{name}.py").read_text()
        called |= set(re.findall(r"\blibrary\.(cvx_\w+)", text))
    assert called and called <= exported, sorted(called - exported)


#: The macros a real <windows.h> defines that have bitten portable C: the
#: 16-bit `near`/`far` qualifiers (always), min/max (unless NOMINMAX) and
#: rpcndr.h's `small`/`hyper` (unless WIN32_LEAN_AND_MEAN).
_WINDOWS_H_STUB = """\
#include <stddef.h>
#define near
#define far
#define pascal
#ifndef NOMINMAX
#define min(a, b) (((a) < (b)) ? (a) : (b))
#define max(a, b) (((a) > (b)) ? (a) : (b))
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define small char
#define hyper long long
#endif
#define interface struct
#define CONST const
#define VOID void
#define IN
#define OUT
#define OPTIONAL
#define WINAPI
#define INFINITE 0xFFFFFFFFu
typedef void *HANDLE;
typedef unsigned long DWORD;
typedef void *LPVOID;
typedef DWORD (WINAPI *LPTHREAD_START_ROUTINE)(LPVOID);
HANDLE CreateThread(void *, size_t, LPTHREAD_START_ROUTINE, LPVOID, DWORD, DWORD *);
DWORD WaitForSingleObject(HANDLE, DWORD);
int CloseHandle(HANDLE);
typedef long long LONG64;
LONG64 InterlockedIncrement64(volatile LONG64 *);
typedef int BOOL;
typedef unsigned long ULONG;
typedef struct { void *Ptr; } SRWLOCK, *PSRWLOCK;
typedef struct { void *Ptr; } CONDITION_VARIABLE, *PCONDITION_VARIABLE;
void InitializeSRWLock(PSRWLOCK);
void AcquireSRWLockExclusive(PSRWLOCK);
void ReleaseSRWLockExclusive(PSRWLOCK);
void InitializeConditionVariable(PCONDITION_VARIABLE);
BOOL SleepConditionVariableSRW(PCONDITION_VARIABLE, PSRWLOCK, DWORD, ULONG);
void WakeAllConditionVariable(PCONDITION_VARIABLE);
"""

#: Warnings that catch what MSVC rejects (VLAs, extensions) or reads
#: differently (narrowing an int64_t index).
_KERNEL_WARNINGS = ["-std=c11", "-Wall", "-Wextra", "-Wpedantic", "-Wvla", "-Wconversion",
                    "-Werror"]


@pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")
@pytest.mark.parametrize("windows", [False, True], ids=["host", "windows-branch"])
@pytest.mark.parametrize("source", ["atlas_transport.c", "atlas_hydrology.c"])
def test_the_kernel_source_compiles_warning_free_and_on_the_windows_branch(tmp_path, windows, source):
    """No MSVC runs here, so the _WIN32 branch is compiled by this host's cc
    against a <windows.h> carrying the real header's troublesome macros: a
    variable once called `near` compiled everywhere but Windows, where the
    build then shipped without the kernel."""
    import subprocess
    command = ["cc", "-fsyntax-only", *_KERNEL_WARNINGS]
    if windows:
        (tmp_path / "windows.h").write_text(_WINDOWS_H_STUB)
        command += ["-D_WIN32", "-D__declspec(x)=", f"-I{tmp_path}"]
    command.append(str(ROOT / "native" / "atlas_transport" / source))
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]


@pytest.mark.parametrize("check", [{"ok": True}, {"ok": True, "threads": 1}])
def test_a_kernel_not_checked_over_threads_is_left_out(tmp_path, monkeypatch, check):
    """The self-check must have split the kernel over threads and matched one thread."""
    _kernel_checkout(tmp_path, monkeypatch)
    for name in ("TRANSPORT_KERNEL_NOTE", "TRANSPORT_KERNEL_THREADS"):
        monkeypatch.setattr(desktop_build, name, getattr(desktop_build, name))
    out = tmp_path / "out"
    monkeypatch.setattr(desktop_build, "_compile_transport_kernel_cc",
                        lambda source, library: library.write_bytes(b"kernel") and None)
    monkeypatch.setattr(desktop_build, "_compile_transport_kernel_msvc",
                        lambda source, library: library.write_bytes(b"kernel") and None)
    monkeypatch.setattr(desktop_build, "_check_transport_kernel", lambda library: check)
    assert desktop_build.build_transport_kernel(out) is None
    assert "threads" in desktop_build.TRANSPORT_KERNEL_NOTE


@pytest.mark.skipif(shutil.which("cc") is None and sys.platform != "win32",
                    reason="compiles the transport kernel")
def test_the_compiled_kernel_is_recorded_as_checked_over_threads(tmp_path, monkeypatch):
    _kernel_checkout(tmp_path, monkeypatch)
    for name in ("TRANSPORT_KERNEL_NOTE", "TRANSPORT_KERNEL_THREADS"):
        monkeypatch.setattr(desktop_build, name, getattr(desktop_build, name))
    library = desktop_build.build_transport_kernel(tmp_path / "out")
    if library is None:
        pytest.skip(desktop_build.TRANSPORT_KERNEL_NOTE)
    from world.transport_kernel import CHECK_THREADS
    assert desktop_build.transport_kernel_record(library)["threads_checked"] == CHECK_THREADS


@pytest.mark.parametrize("failure", ["no compiler", "compile error", "self-check"])
def test_a_kernel_that_cannot_be_built_is_said_loudly_and_left_out(tmp_path, monkeypatch, capsys, failure):
    """The kernel is optional everywhere: the build goes on, the record says why."""
    import subprocess
    native = _kernel_checkout(tmp_path, monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    from world.transport_kernel import library_name
    (out / library_name()).write_bytes(b"stale library from older source")
    if failure == "no compiler":
        monkeypatch.setattr(desktop_build.shutil, "which", lambda name: None)
        monkeypatch.setattr(desktop_build, "_compile_transport_kernel_msvc",
                            lambda source, library: "no Microsoft C++ compiler was found (none)")
    elif failure == "compile error":
        def broken(command):
            raise subprocess.CalledProcessError(1, command)
        monkeypatch.setattr(desktop_build.shutil, "which", lambda name: "/usr/bin/cc")
        monkeypatch.setattr(desktop_build, "run", broken)
        monkeypatch.setattr(desktop_build, "_compile_transport_kernel_msvc",
                            lambda source, library: broken(["cl"]))
    else:
        monkeypatch.setattr(desktop_build, "_compile_transport_kernel_cc",
                            lambda source, library: library.write_bytes(b"no exports"))
        monkeypatch.setattr(desktop_build, "_compile_transport_kernel_msvc",
                            lambda source, library: library.write_bytes(b"no exports"))
        monkeypatch.setattr(desktop_build, "_check_transport_kernel",
                            lambda library: {"ok": False, "reason": "could not be loaded: no symbol"})

    assert desktop_build.build_transport_kernel(out) is None

    # A library left by an earlier build never survives to be bundled.
    assert not (out / library_name()).exists()
    assert "WITHOUT THE TRANSPORT KERNEL" in capsys.readouterr().out
    record = desktop_build.transport_kernel_record(None)
    assert record["bundled"] is False and record["reason"] == desktop_build.TRANSPORT_KERNEL_NOTE
    assert record["reason"]
    assert (native / "atlas_transport.c").is_file()


def test_the_spec_bundles_only_the_kernel_this_build_compiled():
    spec = (ROOT / "desktop" / "build" / "cartovox.spec").read_text()
    assert 'TRANSPORT_LIBRARY = DESKTOP / ".build" / "transport-kernel" / (' in spec
    assert desktop_build.TRANSPORT_BUILD_DIR == desktop_build.BUILD_ROOT / "transport-kernel"
    source = (ROOT / "desktop" / "build" / "build.py").read_text()
    assert "transport_kernel = build_transport_kernel(TRANSPORT_BUILD_DIR)" in source
    assert "transport_kernel=transport_kernel_record(transport_kernel)" in source


def test_the_bundle_is_held_to_its_build_records_kernel(tmp_path, monkeypatch):
    from world.transport_kernel import library_name
    name = library_name()
    executable = tmp_path / "CartoVox"
    library = tmp_path / "_internal" / "native" / "atlas_transport" / name
    built = {"bundled": True, "file": name, "sha256": "0" * 64, "threads_checked": 4}
    unthreaded = {"bundled": True, "file": name, "sha256": "0" * 64}
    absent = {"bundled": False, "reason": "no cc on this host"}
    with pytest.raises(RuntimeError, match="does not say"):
        desktop_build.verify_frozen_transport_kernel(executable, None)
    with pytest.raises(RuntimeError, match="does not carry it"):
        desktop_build.verify_frozen_transport_kernel(executable, built)
    assert desktop_build.verify_frozen_transport_kernel(executable, absent) is None
    library.parent.mkdir(parents=True)
    library.write_bytes(b"kernel")
    assert desktop_build.verify_frozen_transport_kernel(executable, built) == library
    with pytest.raises(RuntimeError, match="checked split over threads"):
        desktop_build.verify_frozen_transport_kernel(executable, unthreaded)
    with pytest.raises(RuntimeError, match="compiled no transport kernel"):
        desktop_build.verify_frozen_transport_kernel(executable, absent)
    import hashlib
    monkeypatch.setattr(desktop_build, "TRANSPORT_KERNEL_THREADS", 4)
    assert desktop_build.transport_kernel_record(library) == {
        "bundled": True, "file": name, "bytes": 6,
        "sha256": hashlib.sha256(b"kernel").hexdigest(), "threads_checked": 4}


def test_the_build_record_says_whether_the_kernel_is_bundled(tmp_path):
    from desktop.build.build_provenance import write_build_provenance
    _sbom, path = write_build_provenance(
        tmp_path / "with", transport_kernel={"bundled": True, "file": "k.dylib",
                                             "sha256": "a" * 64, "bytes": 1})
    assert json.loads(path.read_text())["transport_kernel"]["bundled"] is True
    _sbom, path = write_build_provenance(tmp_path / "without")
    assert json.loads(path.read_text())["transport_kernel"]["bundled"] is False


def test_the_packaged_smoke_requires_a_carried_kernel_to_load(tmp_path):
    from desktop.build import smoke_frozen_app as smoke
    from desktop import lifecycle
    import inspect
    executable = tmp_path / "CartoVox"
    logs = tmp_path / "logs"
    logs.mkdir()
    # No kernel in the bundle: nothing to prove.
    assert smoke.verify_transport_kernel_loaded(executable, logs) is None
    library = tmp_path / "_internal" / "native" / "atlas_transport" / "cartovox_transport.dll"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"MZ")
    with pytest.raises(RuntimeError, match="never said"):
        smoke.verify_transport_kernel_loaded(executable, logs)
    server_log = logs / lifecycle.SERVER_LOG_FILENAME
    server_log.write_text("x Moisture transport kernel: not loaded (could not be loaded: "
                          "function 'cvx_substep_by_receiver' not found); the NumPy path runs\n")
    with pytest.raises(RuntimeError, match="did not load it"):
        smoke.verify_transport_kernel_loaded(executable, logs)
    # A library from before the threaded kernel would not load at all; a line
    # without the word is an app that no longer says what it loaded.
    server_log.write_text("x Moisture transport kernel: loaded from C:/CartoVox/_internal/native\n")
    with pytest.raises(RuntimeError, match="threaded"):
        smoke.verify_transport_kernel_loaded(executable, logs)
    server_log.write_text("x Moisture transport kernel: loaded from C:/CartoVox/_internal/native "
                          "(threaded, up to 8 threads a call)\n")
    assert smoke.verify_transport_kernel_loaded(executable, logs).startswith("loaded")
    # The worker writes that line once it serves, from the loader's own summary.
    assert ('logger.info("Moisture transport kernel: %s", transport_kernel.summary())'
            in inspect.getsource(lifecycle._log_native_kernels))
    assert "_log_native_kernels" in inspect.getsource(lifecycle.run_server_worker)


def test_every_installer_opens_a_double_clicked_project_in_cartovox():
    """A .cartovox project backup belongs to CartoVox on each system: the
    Mac bundle declares and owns the type, the Windows installer registers
    it for the user (and the uninstaller removes it), and the Linux package
    names its MIME type (tested with the package tree above)."""
    spec = (ROOT / "desktop" / "build" / "cartovox.spec").read_text(encoding="utf-8")
    assert '"CFBundleDocumentTypes"' in spec and '"UTExportedTypeDeclarations"' in spec
    assert '"public.filename-extension": ["cartovox"]' in spec
    assert '"LSHandlerRank": "Owner"' in spec
    assert 'PROJECT_UTI = f"{APP_BUNDLE_ID}.project"' in spec
    nsi = (ROOT / "desktop" / "installer" / "windows" / "cartovox.nsi").read_text(
        encoding="utf-8")
    install, uninstall = nsi.split('Section "Uninstall"')
    assert r'WriteRegStr SHCTX "Software\Classes\.cartovox" "" "CartoVox.Project"' in install
    assert r"""'"$INSTDIR\CartoVox.exe" "%1"'""" in install
    assert r'DeleteRegKey SHCTX "Software\Classes\CartoVox.Project"' in uninstall
    assert "SHChangeNotify" in install and "SHChangeNotify" in uninstall
    # The launcher takes the file from its arguments (Windows, Linux) or from
    # Finder's open-documents event (macOS).
    launcher = (ROOT / "desktop" / "launcher.py").read_text(encoding="utf-8")
    assert "launch_files = project_paths(sys.argv[1:])" in launcher
    assert "app_menu.accept_opened_files(shell.open_paths)" in launcher


def test_a_personal_copy_that_lost_its_registration_can_be_upgraded():
    """Two personal copies share HKCU Software\\CartoVox, so uninstalling one
    orphans the other. Setup refused that folder as not empty and its own
    uninstaller called it unregistered (the owner's PC, 1.1.3). A personal
    setup now takes a folder that holds CartoVox's program, uninstaller and
    app folder; a shared setup still refuses any unregistered folder."""
    nsi = (ROOT / "desktop" / "installer" / "windows" / "cartovox.nsi").read_text(
        encoding="utf-8")
    section = nsi.split('Section "CartoVox" SEC_MAIN', 1)[1].split("  directory_ready:", 1)[0]
    rule = section[section.index("${DirState}"):]
    assert rule.index("StrCmp $AllUsers 1 refuse_directory") < rule.index("IfFileExists")
    for part in (r"$INSTDIR\CartoVox.exe", r"$INSTDIR\Uninstall CartoVox.exe",
                 r"$INSTDIR\_internal\*.*"):
        assert f'IfFileExists "{part}"' in rule
    assert "$INSTDIR is not empty and is not a CartoVox installation" in rule


def test_the_frozen_app_carries_every_matplotlib_backend_the_source_saves_with():
    """savefig chooses its backend by name from the file format, so PyInstaller
    sees only Agg; the 1.0 Linux app could not draw a place almanac (SVG)."""
    import re
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(encoding="utf-8")
    source = "\n".join(path.read_text(encoding="utf-8") for folder in ("world", "studio_routes")
                       for path in (root / folder).rglob("*.py"))
    formats = set(re.findall(r"format\s*=\s*[\"'](svg|pdf|ps|eps)[\"']", source))
    formats |= {"pdf"} if "PdfPages" in source else set()
    formats |= {"svg"} if re.search(r"fmt\s*==\s*[\"']svg[\"']|[\"']svg[\"']\s*:", source) else set()
    assert {"svg", "pdf"} <= formats, formats
    for name in formats | {"agg"}:
        assert f'"matplotlib.backends.backend_{name}"' in spec, name
