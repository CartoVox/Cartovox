import base64
import io
import json
import plistlib
import stat
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop import updates
from desktop.build.build import verify_update_licences
from desktop.build.publish_updates import sign_release
from desktop.update_install import _unpack_app, _windows_shared_install, windows_handoff
from desktop.update_manifest import (
    ASSET_SUFFIXES, MANIFEST_URL, ReleaseSource, UpdateError, download, verify_frozen_crypto, verify_manifest,
)
from desktop.version import APP_BUNDLE_ID, APP_VERSION, version_tuple

# The announced release is always the one after the running app's, so the
# tests keep offering an update whatever version main carries; the version
# bump to 1.0.1 left them announcing the running version, which is no update.
_major, _minor, _patch = version_tuple(APP_VERSION)
NEXT_VERSION = f"{_major}.{_minor}.{_patch + 1}"


@pytest.fixture
def announcement(tmp_path):
    files = {}
    for platform, suffix in ASSET_SUFFIXES.items():
        file = tmp_path / f"{platform}{suffix}"
        file.write_bytes(b"CartoVox release asset")
        files[platform] = file
    key = Ed25519PrivateKey.generate()
    source = ReleaseSource()
    wire = sign_release(NEXT_VERSION, APP_VERSION, "2026-11-21", files, key, source)
    return source, wire, key.public_key().public_bytes_raw(), files


def test_manifest_signature_binds_version_and_every_asset(announcement):
    source, wire, key, files = announcement
    release = verify_manifest(wire, source, key)
    assert release.version == NEXT_VERSION
    assert release.minimum_version == APP_VERSION
    for platform, file in files.items():
        asset = release.assets[platform]
        assert asset.name == file.name
        assert asset.url.endswith(f"/download/v{NEXT_VERSION}/{file.name}")
        assert asset.size == file.stat().st_size
    altered = json.loads(wire)
    altered["release"]["assets"]["windows-x64"]["size"] += 1
    with pytest.raises(UpdateError, match="could not be verified"):
        verify_manifest(json.dumps(altered).encode(), source, key)
    with pytest.raises(UpdateError, match="could not be verified"):
        verify_manifest(b'{"signature":null,' + wire.lstrip()[1:], source, key)


@pytest.mark.parametrize(("running", "offered"), [("1.0.1", "1.1"), ("1.1", "1.1.1")])
def test_signed_minor_announcement_reaches_the_update_offer(tmp_path, monkeypatch, announcement, running, offered):
    source, _, _, files = announcement
    signer = Ed25519PrivateKey.generate()
    wire = sign_release(offered, running, "2026-11-27", files, signer, source)
    monkeypatch.setattr(ReleaseSource, "open", lambda self, url: io.BytesIO(wire))
    from desktop.update_manifest import read_release, version_parts
    monkeypatch.setattr(updates, "read_release", lambda location: read_release(location, signer.public_key().public_bytes_raw()))
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, version=running,
                                     asset_key="windows-x64", source=source)
    updater.check(manual=True)
    state = wait_for_phase(updater, "offer")
    assert state["version"] == offered and state["running_version"] == running and state["can_restart"]
    assert updater.release.notes_url.endswith("/tag/v" + offered)
    assert version_parts("1.1.0") == version_parts("1.1")


def test_frozen_crypto_smoke_verifies_the_public_test_vector():
    verify_frozen_crypto()


def test_installer_payload_requires_both_crypto_licences(tmp_path):
    internal = tmp_path / "_internal"
    distribution = internal / "cryptography-50.0.2.dist-info"
    licences = distribution / "licenses"
    licences.mkdir(parents=True)
    (distribution / "METADATA").write_text("Name: cryptography\nVersion: 50.0.2\n")
    (licences / "LICENSE.APACHE").write_text("Apache licence")
    executable = tmp_path / "CartoVox"
    with pytest.raises(RuntimeError, match="missing cryptography's LICENSE.BSD"):
        verify_update_licences(executable)
    (licences / "LICENSE.BSD").write_text("BSD licence")
    assert verify_update_licences(executable) == licences


def test_release_transport_checks_the_exact_allowed_hosts_and_scheme(monkeypatch):
    source = ReleaseSource()
    assert source.manifest_url == MANIFEST_URL
    for url in [MANIFEST_URL, "https://objects.githubusercontent.com/a",
                "https://release-assets.githubusercontent.com/a?token=asset"]:
        source.validate_url(url)
    for url in ["http://github.com/a", "https://github.com.example.org/a", "https://github.com:82/a",
                "https://author@github.com/a", "https://127.0.0.1:47284/a"]:
        with pytest.raises(UpdateError, match="unsupported download address"):
            source.validate_url(url)
    source = ReleaseSource("http://127.0.0.1:47284")
    source.validate_url(source.manifest_url)
    with pytest.raises(UpdateError):
        source.validate_url(MANIFEST_URL)

    class RedirectProbe:
        def open(self, request, *, timeout):
            assert request.method == "GET"
            assert request.headers == {"User-agent": "CartoVox", "Accept-encoding": "identity"}
            with pytest.raises(UpdateError):
                redirect.redirect_request(request, None, 302, "Found", {}, "https://example.org/release")
            return io.BytesIO(b"release")

    def opener(_no_proxy, policy, _tls):
        nonlocal redirect
        redirect = policy
        return RedirectProbe()

    redirect = None
    monkeypatch.setattr("desktop.update_manifest.build_opener", opener)
    assert source.open(source.manifest_url).read() == b"release"


def test_download_resumes_and_publishes_only_a_matching_file(tmp_path, announcement):
    source, wire, key, files = announcement
    asset = verify_manifest(wire, source, key).assets["windows-x64"]
    content = files["windows-x64"].read_bytes()
    folder = tmp_path / "download"
    folder.mkdir()
    partial = folder / (asset.name + ".part")
    partial.write_bytes(content[:5])
    offsets = []
    received = []

    class Server:
        def open(self, url, offset):
            assert url == asset.url
            offsets.append(offset)
            response = io.BytesIO(content[offset:] if offset else b"!" * len(content))
            response.status = 206 if offset else 200
            response.headers = {"Content-Range": f"bytes {offset}-{len(content)-1}/{len(content)}"}
            return response

    archive = download(Server(), asset, folder, progress=received.append)
    assert offsets == [5]
    assert received == [5, len(content)]
    assert archive.read_bytes() == content
    assert not partial.exists()
    archive.unlink()
    with pytest.raises(UpdateError, match="The download was damaged"):
        download(Server(), asset, folder, progress=received.append)
    assert not (partial.exists() or archive.exists())


def wait_for_phase(updater, expected):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        state = updater.snapshot()
        if state["phase"] == expected:
            return state
        time.sleep(0.005)
    pytest.fail(f"Updater did not reach {expected!r}: {updater.snapshot()}")


SHIPPED_AUTOMATIC = updates.DesktopUpdates.automatic


@pytest.fixture(autouse=True)
def automatic_checks_on(monkeypatch):
    """These tests exercise the updater with automatic checks on, as an
    author who turned them on has; the shipped default is off."""
    monkeypatch.setattr(updates.DesktopUpdates, "automatic",
                        property(lambda self: self.prefs.get("automatic") is not False))


def test_automatic_checks_are_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(updates.DesktopUpdates, "automatic", SHIPPED_AUTOMATIC)
    monkeypatch.setattr(updates, "read_release", lambda _current: pytest.fail("checked"))
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="windows-x64")
    assert updater.snapshot()["automatic"] is False
    assert updater.check()["phase"] == "idle"
    updater.set_automatic(True)
    assert updater.snapshot()["automatic"] is True


def test_auto_preference_daily_limit_skip_and_missing_connection(tmp_path, monkeypatch, announcement):
    source, wire, key, _ = announcement
    release = verify_manifest(wire, source, key)
    reads = []

    def read(current):
        reads.append(current)
        if len(reads) == 3:
            raise OSError("Offline")
        return release

    monkeypatch.setattr(updates, "read_release", read)
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="windows-x64")
    assert updater.snapshot()["automatic"]
    updater.set_automatic(False)
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="windows-x64")
    assert updater.check()["phase"] == "idle"
    assert reads == []
    updater.set_automatic(True)
    updater.check()
    assert wait_for_phase(updater, "offer")["version"] == NEXT_VERSION
    updater.dismiss(skip=True)
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="windows-x64")
    assert updater.check()["phase"] == "idle"
    assert len(reads) == 1
    updater.check(manual=True)
    assert wait_for_phase(updater, "offer")["manual"]
    updater.prefs["checked_at"] -= updates.CHECK_INTERVAL + 1
    updater.check()
    assert wait_for_phase(updater, "idle")["message"] is None
    assert len(reads) == 3


def test_a_skipped_version_can_be_found_and_installed_again(tmp_path, monkeypatch, announcement):
    """A Skip pressed by accident is never final: Settings keeps saying which
    version was skipped, Stop skipping offers it again (with or without a
    fresh check), a manual check clears the skip, and a newer release
    arrives with no skip carried over."""
    source, wire, key, files = announcement
    release = verify_manifest(wire, source, key)
    reads = []
    monkeypatch.setattr(updates, "read_release", lambda _: reads.append(1) or release)
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="windows-x64")
    updater.check()
    wait_for_phase(updater, "offer")
    skipped = updater.dismiss(skip=True)
    assert skipped["phase"] == "idle" and skipped["version"] is None
    assert skipped["skipped"] == NEXT_VERSION

    # This session still holds the release: Stop skipping offers it at once.
    again = updater.unskip()
    assert again["phase"] == "offer" and again["version"] == NEXT_VERSION
    assert again["skipped"] is None and len(reads) == 1
    assert "skipped" not in json.loads((tmp_path / "updates" / "preferences.json").read_text())

    # After a restart the skip is read from the preferences, and Stop
    # skipping checks again for the release.
    updater.dismiss(skip=True)
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="windows-x64")
    assert updater.snapshot()["skipped"] == NEXT_VERSION
    updater.unskip()
    assert wait_for_phase(updater, "offer")["version"] == NEXT_VERSION
    assert updater.snapshot()["skipped"] is None and len(reads) == 2

    # Check for updates is the author asking: the skip goes.
    updater.dismiss(skip=True)
    updater.check(manual=True)
    assert wait_for_phase(updater, "offer")["skipped"] is None
    assert "skipped" not in updater.prefs

    # A newer release than the skipped one carries no skip.
    updater.dismiss(skip=True)
    signer = Ed25519PrivateKey.generate()
    later = f"{_major}.{_minor}.{_patch + 2}"
    newer = verify_manifest(sign_release(later, APP_VERSION, "2026-11-22", files, signer, source),
                            source, signer.public_key().public_bytes_raw())
    monkeypatch.setattr(updates, "read_release", lambda _: newer)
    updater.prefs["checked_at"] = 0
    updater.check()
    assert wait_for_phase(updater, "offer")["version"] == later
    assert updater.snapshot()["skipped"] is None and "skipped" not in updater.prefs

    # A skip of a version this app already runs, or garbage, says nothing.
    updater.prefs["skipped"] = APP_VERSION
    assert updater.snapshot()["skipped"] is None
    updater.prefs["skipped"] = "soon"
    assert updater.snapshot()["skipped"] is None


def test_verified_download_waits_until_work_finishes_and_rechecks_before_restart(tmp_path, monkeypatch, announcement):
    source, wire, key, files = announcement
    release = verify_manifest(wire, source, key)
    idle = threading.Event()
    received = threading.Event()

    def fetch(_source, asset, folder, *, progress):
        received.set()
        progress(asset.size)
        return files["windows-x64"]

    monkeypatch.setattr(updates, "read_release", lambda _: release)
    monkeypatch.setattr(updates, "download", fetch)
    updater = updates.DesktopUpdates(tmp_path, idle=idle.is_set, asset_key="windows-x64")
    updater.check()
    wait_for_phase(updater, "offer")
    assert updater.begin_download()["phase"] == "waiting"
    assert not received.is_set()
    idle.set()
    assert wait_for_phase(updater, "ready")["downloaded"]
    idle.clear()
    assert updater.request_restart()
    assert updater.install_plan() is None
    assert updater.snapshot()["phase"] == "ready"
    idle.set()
    assert updater.request_restart()
    assert updater.install_plan().archive == files["windows-x64"]
    assert updater.snapshot()["phase"] == "closing"


def test_windows_update_matches_registered_shared_folder(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    shared = tmp_path / "Shared Programs" / "CartoVox"
    user = tmp_path / "Current user" / "CartoVox"

    def open_key(hive, path, reserved, flags):
        assert (hive, path, flags) == ("machine", r"Software\CartoVox", 3)
        return nullcontext("scope key")

    registry = SimpleNamespace(HKEY_LOCAL_MACHINE="machine", KEY_READ=1, KEY_WOW64_32KEY=2,
                               OpenKey=open_key, QueryValueEx=lambda key, name: (str(shared), 1))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    assert _windows_shared_install(shared / "CartoVox.exe")
    assert not _windows_shared_install(user / "CartoVox.exe")

    def missing(*args):
        raise FileNotFoundError

    monkeypatch.setattr(registry, "OpenKey", missing)
    assert not _windows_shared_install(user / "CartoVox.exe")


def test_windows_handoff_waits_checks_sha_and_uses_nsis_silent_flag():
    digest = "a" * 64
    argv = windows_handoff(r"C:\Users\O'Neil\Update.exe", r"C:\Program Files\CartoVox.exe", digest, 4321)
    script = base64.b64decode(argv[-1]).decode("utf-16-le")
    assert argv[-2] == "-EncodedCommand"
    assert script.index("Wait-Process") < script.index("Get-FileHash") < script.index("Start-Process")
    assert "Get-Process -Id 4321" in script
    assert "-Timeout" not in script
    assert "O''Neil\\Update.exe" in script
    assert digest in script
    assert "-ArgumentList '/S' -PassThru -Wait" in script
    assert "if ($exitCode -eq 0)" in script
    installer = Path(__file__).resolve().parents[1] / "desktop/installer/windows/cartovox.nsi"
    assert "RequestExecutionLevel user" in installer.read_text()
    assert "-Verb RunAs" not in script
    admin = windows_handoff("update.exe", "CartoVox.exe", digest, 4321, all_users=True)
    shared_script = base64.b64decode(admin[-1]).decode("utf-16-le")
    assert "-ArgumentList '/AllUsers /S' -Verb RunAs -PassThru -Wait" in shared_script
    assert shared_script.index("Get-FileHash") < shared_script.index("-Verb RunAs")


@pytest.mark.skipif(sys.platform == "win32", reason="Mac bundle permissions and symbolic links")
def test_mac_zip_preserves_safe_links_and_requires_bundle_identity(tmp_path):
    archive = tmp_path / "CartoVox.zip"
    facts = {"CFBundleIdentifier": APP_BUNDLE_ID, "CFBundleShortVersionString": "1.0.1",
             "CFBundleExecutable": "CartoVox"}
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("CartoVox.app/Contents/Info.plist", plistlib.dumps(facts))
        entry = zipfile.ZipInfo("CartoVox.app/Contents/MacOS/CartoVox")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFREG | 0o755) << 16
        zipped.writestr(entry, "executable")
        alias = zipfile.ZipInfo("CartoVox.app/Contents/alias")
        alias.create_system = 3
        alias.external_attr = (stat.S_IFLNK | 0o777) << 16
        zipped.writestr(alias, "MacOS/CartoVox")
    app, executable = _unpack_app(archive, tmp_path / "release", "1.0.1")
    assert (app / "Contents" / "alias").resolve() == app / "Contents" / "MacOS" / executable
    with pytest.raises(ValueError, match="does not match"):
        _unpack_app(archive, tmp_path / "wrong-version", "1.0.2")


@pytest.mark.skipif(sys.platform == "win32", reason="Mac bundle permissions")
def test_mac_zip_accepts_a_two_number_app_for_an_x_y_0_manifest(tmp_path):
    """CartoVox 1.3 was first signed as 1.3.0 on the update wire; its bundle says 1.3.
    Exact string equality refused every such update and rolled back to 1.2."""
    archive = tmp_path / "CartoVox.zip"
    facts = {"CFBundleIdentifier": APP_BUNDLE_ID, "CFBundleShortVersionString": "1.3",
             "CFBundleExecutable": "CartoVox"}
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("CartoVox.app/Contents/Info.plist", plistlib.dumps(facts))
        entry = zipfile.ZipInfo("CartoVox.app/Contents/MacOS/CartoVox")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFREG | 0o755) << 16
        zipped.writestr(entry, "executable")
    app, executable = _unpack_app(archive, tmp_path / "release", "1.3.0")
    assert executable == "CartoVox"
    with pytest.raises(ValueError, match="does not match"):
        _unpack_app(archive, tmp_path / "patch", "1.3.1")


def test_two_number_releases_are_published_in_their_own_spelling():
    from desktop.build.publish_updates import wire_version

    assert wire_version("1.4") == "1.4"
    assert wire_version("1.3.1") == "1.3.1"
    with pytest.raises(Exception):
        wire_version("1.4-beta")


def test_launch_receipt_accepts_either_spelling_of_the_release(tmp_path):
    from desktop.update_install import _await_launch

    class Running:
        def poll(self):
            return None

    ready = tmp_path / "ready.json"
    ready.write_text(json.dumps({"nonce": "a" * 32, "version": "1.3"}))
    assert _await_launch(Running(), ready, "a" * 32, "1.3.0")
    ready.write_text(json.dumps({"nonce": "b" * 32, "version": "1.3"}))

    class Exited:
        def poll(self):
            return 1

    assert not _await_launch(Exited(), ready, "a" * 32, "1.3.0")
    ready.write_text(json.dumps({"nonce": "a" * 32, "version": "1.2"}))
    assert not _await_launch(Exited(), ready, "a" * 32, "1.3.0")
