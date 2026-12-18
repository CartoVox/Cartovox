"""Linux in-app updates: which copy this is, the .deb helper, and the
portable folder replacing itself with a rollback."""

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop import linux_update, update_install, updates
from desktop.build.publish_updates import sign_release
from desktop.linux_update import (
    DEB_HELPER, HANDED_MESSAGE, SPACE_MESSAGE, UNWRITABLE_MESSAGE, LinuxInstall, _unpack_portable,
    after_launch, apply_portable_update, detect_install, start_linux_handoff, system_environment,
)
from desktop.update_install import InstallPlan
from desktop.update_manifest import ASSET_SUFFIXES, ReleaseSource, verify_manifest
from desktop.version import APP_VERSION, version_tuple

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX folders, links and /bin/sh")

_major, _minor, _patch = version_tuple(APP_VERSION)
NEXT_VERSION = f"{_major}.{_minor}.{_patch + 1}"
TOP = f"CartoVox-{NEXT_VERSION}-Linux-x64-glibc2.34-portable"


def portable_tree(root, version, executable="#!/bin/sh\nexit 0\n"):
    """The layout build.py stages: launcher scripts beside CartoVox/."""
    app = root / "CartoVox"
    record = app / "_internal" / "build-provenance" / "build-record.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"application": {"name": "CartoVox", "version": version}}))
    (app / "CartoVox").write_text(executable)
    (app / "CartoVox").chmod(0o755)
    (root / "run-cartovox").write_text("#!/bin/sh\n")
    (root / "run-cartovox").chmod(0o755)
    return app / "CartoVox"


def pack(archive, folder, extra=()):
    with tarfile.open(archive, "w:gz") as packed:
        packed.add(folder, arcname=folder.name)
        for member, data in extra:
            packed.addfile(member, io.BytesIO(data) if data is not None else None)
    return archive


def link(name, target):
    member = tarfile.TarInfo(name)
    member.type = tarfile.SYMTYPE
    member.linkname = target
    return member, None


@pytest.fixture
def signed(tmp_path):
    """A release announcing the next version, with real files per asset."""
    def make(files, minimum=APP_VERSION):
        for platform, suffix in ASSET_SUFFIXES.items():
            if platform not in files:
                file = tmp_path / "other" / f"{platform}{suffix}"
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(b"asset")
                files[platform] = file
        key = Ed25519PrivateKey.generate()
        source = ReleaseSource()
        wire = sign_release(NEXT_VERSION, minimum, "2026-11-25", files, key, source)
        return verify_manifest(wire, source, key.public_key().public_bytes_raw()), wire, key
    return make


# Which copy this is

def test_detect_tells_the_deb_from_portable_from_a_source_checkout(tmp_path):
    deb = Path("/opt/cartovox/CartoVox")
    owned = detect_install(deb, frozen=True, owner=lambda path: "cartovox", which=lambda _: "/usr/bin/pkexec")
    assert owned == LinuxInstall("deb", Path("/opt/cartovox"), deb, "/usr/bin/pkexec")
    assert owned.asset_key == "linux-x64-deb"
    # A copy under /opt/cartovox dpkg does not own is not the package.
    assert detect_install(deb, frozen=True, owner=lambda path: None, which=lambda _: None) is None
    assert detect_install(deb, frozen=True, owner=lambda path: "cartovox", which=lambda _: None).pkexec is None

    root = tmp_path / "CartoVox-1.0.1-Linux-x64-glibc2.34-portable"
    executable = portable_tree(root, "1.0.1")
    found = detect_install(executable, frozen=True)
    assert found == LinuxInstall("portable", root, executable)
    assert found.asset_key == "linux-x64-portable"
    (root / "run-cartovox").unlink()
    assert detect_install(executable, frozen=True) is None
    # A checkout runs from Python, frozen or not by these paths.
    assert detect_install(deb, frozen=False, owner=lambda path: "cartovox") is None


def test_dpkg_owner_reads_the_package_file_list(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_update, "DPKG_INFO", tmp_path)
    (tmp_path / "cartovox.list").write_text("/opt/cartovox\n/opt/cartovox/CartoVox\n")
    assert linux_update._dpkg_owner(Path("/opt/cartovox/CartoVox")) == "cartovox"

    def query(argv, **_kwargs):
        assert argv == ["dpkg-query", "-S", "/opt/cartovox/Other"]
        return subprocess.CompletedProcess(argv, 0, "cartovox: /opt/cartovox/Other\n", "")

    monkeypatch.setattr(linux_update.subprocess, "run", query)
    assert linux_update._dpkg_owner(Path("/opt/cartovox/Other")) == "cartovox"


def test_system_tools_run_without_the_bundles_libraries(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/cartovox/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    env = system_environment()
    assert env["LD_LIBRARY_PATH"] == "/usr/local/lib" and "LD_LIBRARY_PATH_ORIG" not in env
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    monkeypatch.setattr(sys, "executable", "/opt/cartovox/CartoVox")
    assert "LD_LIBRARY_PATH" not in system_environment()


# What the update offer says

def updater_for(tmp_path, monkeypatch, release, install, key):
    monkeypatch.setattr(updates, "read_release", lambda _: release)
    updater = updates.DesktopUpdates(tmp_path / "data", idle=lambda: True, asset_key=key, install=install)
    updater.check(manual=True)
    deadline = time.monotonic() + 2
    while updater.snapshot()["phase"] != "offer" and time.monotonic() < deadline:
        time.sleep(0.005)
    return updater


def test_the_deb_offers_update_and_restart_only_with_pkexec(tmp_path, monkeypatch, signed):
    release, _wire, _key = signed({})
    deb = Path("/opt/cartovox/CartoVox")
    with_prompt = updater_for(tmp_path, monkeypatch, release,
                              LinuxInstall("deb", deb.parent, deb, "/usr/bin/pkexec"), "linux-x64-deb")
    state = with_prompt.snapshot()
    assert state["can_download"] and state["can_restart"] and state["message"] is None
    without = updater_for(tmp_path, monkeypatch, release, LinuxInstall("deb", deb.parent, deb), "linux-x64-deb")
    state = without.snapshot()
    assert state["can_download"] and not state["can_restart"]
    # A layout CartoVox did not ship downloads as before.
    unknown = updater_for(tmp_path, monkeypatch, release, None, "linux-x64-portable")
    state = unknown.snapshot()
    assert state["can_download"] and not state["can_restart"]


def test_a_portable_folder_restarts_when_writable_and_refuses_plainly(tmp_path, monkeypatch, signed):
    release, _wire, _key = signed({})
    root = tmp_path / "Apps" / "CartoVox"
    executable = portable_tree(root, APP_VERSION)
    install = LinuxInstall("portable", root, executable)
    updater = updater_for(tmp_path, monkeypatch, release, install, "linux-x64-portable")
    state = updater.snapshot()
    assert state["can_download"] and state["can_restart"]

    # Short of space: the download is refused with a reason, Try again stays.
    monkeypatch.setattr(linux_update.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(10, 10, 1))
    refused = updater.begin_download()
    assert refused["phase"] == "error" and refused["message"]["key"] == SPACE_MESSAGE
    assert refused["can_download"]
    monkeypatch.undo()

    # A folder it cannot change: the release page, and why.
    monkeypatch.setattr(linux_update.os, "access", lambda path, mode: Path(path) != root.parent)
    updater = updater_for(tmp_path, monkeypatch, release, install, "linux-x64-portable")
    state = updater.snapshot()
    assert not state["can_download"] and not state["can_restart"]
    assert state["message"]["key"] == UNWRITABLE_MESSAGE


def test_the_reopened_app_says_the_software_installer_took_over(tmp_path):
    folder = tmp_path / "updates"
    folder.mkdir()
    (folder / "handed.json").write_text(json.dumps({"version": APP_VERSION}))
    updater = updates.DesktopUpdates(tmp_path, idle=lambda: True, asset_key="linux-x64-deb")
    state = updater.snapshot()
    assert state["phase"] == "error" and state["message"]["key"] == HANDED_MESSAGE
    assert not (folder / "handed.json").exists()


# The .deb helper

def fake_bin(folder, **programs):
    folder.mkdir(exist_ok=True)
    for name, body in programs.items():
        (folder / name).write_text("#!/bin/sh\n" + body)
        (folder / name).chmod(0o755)
    # The helper also uses these system tools.
    for tool in ("sha256sum", "cut", "date", "mv", "sleep", "cat"):
        found = shutil.which(tool)
        if found is None and tool == "sha256sum":
            (folder / tool).write_text('#!/bin/sh\nshasum -a 256 "$@"\n')
            (folder / tool).chmod(0o755)
        elif found is not None:
            (folder / tool).symlink_to(found)
    return folder


SHELL = shutil.which("dash") or "/bin/sh"


def run_helper(tmp_path, programs, *, digest=None):
    """Run the shipped helper against temp folders with fake system tools."""
    folder = tmp_path / "updates"
    folder.mkdir()
    package = folder / "CartoVox-next-Linux-x64.deb"
    package.write_bytes(b"debian package")
    calls = tmp_path / "calls"
    app = tmp_path / "CartoVox"
    app.write_text(f'#!/bin/sh\necho "reopened $PYINSTALLER_RESET_ENVIRONMENT" >> "{calls}"\n')
    app.chmod(0o755)
    script = tmp_path / "install-deb.sh"
    script.write_text(DEB_HELPER)
    gone = subprocess.Popen(["true"])
    gone.wait()
    bin_dir = fake_bin(tmp_path / "bin", **programs)
    digest = digest or hashlib.sha256(package.read_bytes()).hexdigest()
    finished = subprocess.run(
        [SHELL, str(script), str(gone.pid), str(package), digest, str(folder), APP_VERSION, str(app)],
        env={"PATH": str(bin_dir), "CALLS": str(calls), "HOME": str(tmp_path)}, timeout=60,
    )
    deadline = time.monotonic() + 5
    while "reopened" not in (calls.read_text() if calls.exists() else "") and time.monotonic() < deadline:
        time.sleep(0.02)
    return finished.returncode, calls.read_text().splitlines(), folder, package


def test_deb_helper_installs_with_pkexec_then_reopens(tmp_path):
    code, calls, folder, package = run_helper(tmp_path, {
        "pkexec": 'echo "pkexec $*" >> "$CALLS"\n',
        "apt-get": "exit 0\n",
        "xdg-open": 'echo "xdg-open $*" >> "$CALLS"\n',
    })
    apt = str(tmp_path / "bin" / "apt-get")
    assert code == 0
    assert calls == [f"pkexec {apt} install -y --allow-downgrades=no {package}", "reopened 1"]
    assert not (folder / "failed.json").exists() and not (folder / "handed.json").exists()


def test_deb_helper_hands_a_cancelled_prompt_to_the_software_installer(tmp_path):
    code, calls, folder, package = run_helper(tmp_path, {
        "pkexec": 'echo "pkexec" >> "$CALLS"\nexit 126\n',
        "apt-get": "exit 0\n",
        "xdg-open": 'echo "xdg-open $*" >> "$CALLS"\n',
    })
    assert calls == ["pkexec", f"xdg-open {package}", "reopened 1"]
    assert json.loads((folder / "handed.json").read_text()) == {"version": APP_VERSION}
    assert code == 0


def test_deb_helper_without_pkexec_opens_the_package_with_gio(tmp_path):
    code, calls, folder, package = run_helper(tmp_path, {
        "apt-get": "exit 0\n",
        "gio": 'echo "gio $*" >> "$CALLS"\n',
    })
    assert calls == [f"gio open {package}", "reopened 1"]
    assert (folder / "handed.json").exists()


def test_deb_helper_reports_failures_and_still_reopens(tmp_path):
    # No software installer either: the old version reopens and says so.
    code, calls, folder, _ = run_helper(tmp_path, {"pkexec": "exit 127\n", "apt-get": "exit 0\n"})
    assert calls == ["reopened 1"]
    assert json.loads((folder / "failed.json").read_text()) == {"version": APP_VERSION}


def test_deb_helper_reports_apt_failure(tmp_path):
    code, calls, folder, _ = run_helper(tmp_path, {"pkexec": '"$@"\n', "apt-get": "exit 100\n",
                                                   "xdg-open": 'echo "xdg-open" >> "$CALLS"\n'})
    assert calls == ["reopened 1"]
    assert (folder / "failed.json").exists()
    assert "apt-get stopped with status 100" in (folder / "install-deb.log").read_text()


def test_deb_helper_refuses_a_changed_package(tmp_path):
    code, calls, folder, _ = run_helper(tmp_path, {"pkexec": 'echo "pkexec" >> "$CALLS"\n'}, digest="0" * 64)
    assert code == 1 and calls == ["reopened 1"]
    assert (folder / "failed.json").exists()


def test_deb_helper_is_posix_sh():
    checked = subprocess.run([SHELL, "-n"], input=DEB_HELPER, text=True, capture_output=True)
    assert checked.returncode == 0, checked.stderr
    shellcheck = shutil.which("shellcheck")
    if shellcheck:
        linted = subprocess.run([shellcheck, "-s", "sh", "-"], input=DEB_HELPER, text=True, capture_output=True)
        assert linted.returncode == 0, linted.stdout


def test_deb_handoff_verifies_writes_the_helper_and_detaches(tmp_path, monkeypatch, signed):
    package = tmp_path / "CartoVox-next-Linux-x64.deb"
    package.write_bytes(b"debian package")
    release, _wire, _key = signed({"linux-x64-deb": package})
    deb = Path("/opt/cartovox/CartoVox")
    monkeypatch.setattr(linux_update, "detect_install",
                        lambda _executable: LinuxInstall("deb", deb.parent, deb, "/usr/bin/pkexec"))
    started = []
    monkeypatch.setattr(linux_update.subprocess, "Popen", lambda argv, **kwargs: started.append((argv, kwargs)))
    (tmp_path / "data" / "updates").mkdir(parents=True)
    (tmp_path / "data" / "updates" / "failed.json").write_text("{}")
    start_linux_handoff(InstallPlan(package, release, ReleaseSource(), tmp_path / "data"), str(deb))
    (argv, kwargs), = started
    script = tmp_path / "data" / "updates" / "install-deb.sh"
    assert argv == ["/bin/sh", str(script), str(os.getpid()), str(package),
                    release.assets["linux-x64-deb"].sha256, str(script.parent), APP_VERSION, str(deb)]
    assert kwargs["start_new_session"] and script.read_text() == DEB_HELPER
    assert not (script.parent / "failed.json").exists()
    package.write_bytes(b"changed")
    with pytest.raises(Exception, match="damaged"):
        start_linux_handoff(InstallPlan(package, release, ReleaseSource(), tmp_path / "data"), str(deb))


# The portable folder

def test_portable_unpack_accepts_the_shipped_layout_and_its_links(tmp_path):
    staged = tmp_path / "build" / TOP
    portable_tree(staged, NEXT_VERSION)
    (staged / "CartoVox" / "_internal" / "libQt.so.6").symlink_to("build-provenance/build-record.json")
    archive = pack(tmp_path / "new.tar.gz", staged)
    top = _unpack_portable(archive, tmp_path / "out", NEXT_VERSION)
    assert top == tmp_path / "out" / TOP
    assert (top / "CartoVox" / "_internal" / "libQt.so.6").resolve().is_file()


def test_portable_unpack_accepts_a_two_number_build_for_its_x_y_0_wire_version(tmp_path):
    """A 1.3 build record matches the release the wire signs as 1.3.0."""
    top_name = "CartoVox-1.3-Linux-x64-glibc2.34-portable"
    staged = tmp_path / "build" / top_name
    portable_tree(staged, "1.3")
    archive = pack(tmp_path / "new.tar.gz", staged)
    assert _unpack_portable(archive, tmp_path / "out", "1.3.0") == tmp_path / "out" / top_name
    with pytest.raises(ValueError, match="does not match"):
        _unpack_portable(archive, tmp_path / "out-patch", "1.3.1")


@pytest.mark.parametrize("problem", ["slip", "absolute", "outside-link", "through-link", "missing-exe",
                                     "wrong-version", "two-roots", "device"])
def test_portable_unpack_refuses_unsafe_or_wrong_archives(tmp_path, problem):
    staged = tmp_path / "build" / TOP
    portable_tree(staged, "9.9.9" if problem == "wrong-version" else NEXT_VERSION)
    extra = []
    if problem == "slip":
        member = tarfile.TarInfo(f"{TOP}/../escaped")
        member.size = 1
        extra.append((member, b"x"))
    elif problem == "absolute":
        member = tarfile.TarInfo("/tmp/escaped")
        member.size = 1
        extra.append((member, b"x"))
    elif problem == "outside-link":
        extra.append(link(f"{TOP}/CartoVox/out", "../../.."))
    elif problem == "through-link":
        extra.append(link(f"{TOP}/CartoVox/dir", "_internal"))
        member = tarfile.TarInfo(f"{TOP}/CartoVox/dir/planted")
        member.size = 1
        extra.append((member, b"x"))
    elif problem == "missing-exe":
        (staged / "CartoVox" / "CartoVox").unlink()
    elif problem == "two-roots":
        member = tarfile.TarInfo("second/file")
        member.size = 1
        extra.append((member, b"x"))
    elif problem == "device":
        member = tarfile.TarInfo(f"{TOP}/CartoVox/fifo")
        member.type = tarfile.FIFOTYPE
        extra.append((member, None))
    archive = pack(tmp_path / "new.tar.gz", staged, extra)
    with pytest.raises((ValueError, tarfile.TarError)):
        _unpack_portable(archive, tmp_path / "out", NEXT_VERSION)
    assert not (tmp_path / "escaped").exists() and not Path("/tmp/escaped").exists()


def portable_case(tmp_path, signed, new_executable):
    """An installed portable folder, a downloaded next version, and the
    handoff file the closing app writes."""
    root = tmp_path / "Apps" / "CartoVox-portable"
    old_exe = portable_tree(root, APP_VERSION)
    (root / "CartoVox" / "author-note").write_text("old copy")
    staged = tmp_path / "build" / TOP
    portable_tree(staged, NEXT_VERSION, new_executable)
    data = tmp_path / "data"
    folder = data / "updates" / NEXT_VERSION
    folder.mkdir(parents=True)
    archive = pack(folder / f"{TOP}.tar.gz", staged)
    release, wire, key = signed({"linux-x64-portable": archive})
    handoff = data / "updates" / "apply.json"
    handoff.write_text(json.dumps({"manifest": base64.b64encode(release.manifest).decode("ascii"),
                                   "archive": str(archive), "parent": 999_999_999}))
    return root, old_exe, data, archive, wire, key


def run_portable(monkeypatch, root, old_exe, data, wire, key):
    monkeypatch.setattr(linux_update, "detect_install", lambda _e: LinuxInstall("portable", root, old_exe))
    monkeypatch.setattr(linux_update, "verify_manifest",
                        lambda manifest, source: verify_manifest(wire, source, key.public_key().public_bytes_raw()))
    monkeypatch.setattr(update_install, "HELPER_WAIT_SECONDS", 5)
    return apply_portable_update(data / "updates" / "apply.json", data, ReleaseSource(), executable=str(old_exe))


def test_portable_swap_launches_the_new_folder_and_removes_the_old(tmp_path, monkeypatch, signed):
    # The new app writes the launch receipt mark_launched writes.
    receipt = (f'#!/bin/sh\nprintf \'{{"nonce": "%s", "version": "{NEXT_VERSION}"}}\' "$CARTOVOX_UPDATE_READY" '
               f'> "{tmp_path}/data/updates/ready.json"\n')
    root, old_exe, data, archive, wire, key = portable_case(tmp_path, signed, receipt)
    assert run_portable(monkeypatch, root, old_exe, data, wire, key) == 0
    record = json.loads((root / "CartoVox" / linux_update.BUILD_RECORD).read_text())
    assert record["application"]["version"] == NEXT_VERSION
    assert not (root / "CartoVox" / "author-note").exists()
    assert list(root.parent.iterdir()) == [root]
    assert not archive.exists() and not (data / "updates" / "failed.json").exists()


def test_portable_swap_rolls_back_when_the_new_app_does_not_start(tmp_path, monkeypatch, signed):
    root, old_exe, data, archive, wire, key = portable_case(tmp_path, signed, "#!/bin/sh\nexit 3\n")
    reopened = []
    real_popen = subprocess.Popen

    def popen(argv, **kwargs):
        # The same path holds the new app until the rollback; only the
        # reopening carries no launch nonce.
        if argv == [str(old_exe)] and update_install.READY_ENV not in kwargs["env"]:
            reopened.append(argv)
            return None
        return real_popen(argv, **kwargs)

    monkeypatch.setattr(linux_update.subprocess, "Popen", popen)
    assert run_portable(monkeypatch, root, old_exe, data, wire, key) == 1
    assert (root / "CartoVox" / "author-note").read_text() == "old copy"
    record = json.loads((root / "CartoVox" / linux_update.BUILD_RECORD).read_text())
    assert record["application"]["version"] == APP_VERSION
    assert list(root.parent.iterdir()) == [root]
    assert reopened == [[str(old_exe)]]
    assert json.loads((data / "updates" / "failed.json").read_text()) == {"version": APP_VERSION}


def test_portable_swap_refuses_an_unwritable_folder_or_short_disk(tmp_path, monkeypatch, signed):
    root, old_exe, data, archive, wire, key = portable_case(tmp_path, signed, "#!/bin/sh\nexit 0\n")
    monkeypatch.setattr(linux_update.subprocess, "Popen", lambda argv, **kwargs: None)
    monkeypatch.setattr(linux_update.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(10, 10, 1))
    assert run_portable(monkeypatch, root, old_exe, data, wire, key) == 1
    assert (root / "CartoVox" / "author-note").exists() and list(root.parent.iterdir()) == [root]
    assert (data / "updates" / "failed.json").exists()
    assert LinuxInstall("portable", root, old_exe).refusal(archive.stat().st_size) == SPACE_MESSAGE
    root.parent.chmod(0o555)
    try:
        if os.access(root.parent, os.W_OK):
            pytest.skip("Running as root")
        assert LinuxInstall("portable", root, old_exe).refusal() == UNWRITABLE_MESSAGE
    finally:
        root.parent.chmod(0o755)


def test_after_launch_clears_reached_downloads_and_the_old_folder(tmp_path):
    root = tmp_path / "Apps" / "CartoVox"
    executable = portable_tree(root, APP_VERSION)
    leftover = root.parent / (linux_update.STAGING_PREFIX + "abc")
    (leftover / ".previous").mkdir(parents=True)
    folder = tmp_path / "data" / "updates"
    for version in (APP_VERSION, NEXT_VERSION):
        (folder / version).mkdir(parents=True)
    (folder / "preferences.json").write_text("{}")
    (folder / "leftover.json").write_text(json.dumps({"path": str(leftover)}))
    after_launch(tmp_path / "data", LinuxInstall("portable", root, executable))
    assert sorted(path.name for path in folder.iterdir()) == [NEXT_VERSION, "preferences.json"]
    assert not leftover.exists() and root.exists()
