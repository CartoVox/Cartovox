"""Apply a verified desktop update after the running application has exited."""

from __future__ import annotations

import base64
import ctypes
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import stat
import subprocess
import sys
from tempfile import mkdtemp
import threading
import time
from uuid import uuid4
import zipfile

from desktop.update_manifest import (
    MAX_ASSET_BYTES, Release, ReleaseSource, UpdateError, same_version, verify_asset, verify_manifest, version_parts,
)
from desktop.version import APP_BUNDLE_ID, APP_VERSION
from world.manifest import atomic_write_json
from world.ui_text import Text
from world.windows_safe import process_alive


APPLY_FLAG = "--apply-cartovox-update"
READY_NAME = "ready.json"
READY_ENV = "CARTOVOX_UPDATE_READY"
HELPER_WAIT_SECONDS = 60
RENAME_SWAP = 0x00000002
_ready_lock = threading.Lock()


@dataclass(frozen=True)
class InstallPlan:
    archive: Path
    release: Release
    source: ReleaseSource
    data_dir: Path


def mac_bundle(executable):
    entry = Path(executable).absolute()
    bundle = entry.parent.parent.parent
    try:
        if (bundle.suffix != ".app" or entry.parent.relative_to(bundle).parts != ("Contents", "MacOS")
                or bundle.is_symlink() or "/AppTranslocation/" in str(bundle)
                or os.statvfs(bundle).f_flag & os.ST_RDONLY or not os.access(bundle.parent, os.W_OK)):
            raise ValueError("The bundle cannot be replaced")
        with (bundle / "Contents" / "Info.plist").open("rb") as stream:
            facts = plistlib.load(stream)
        if facts["CFBundleIdentifier"] != APP_BUNDLE_ID:
            raise ValueError("Wrong bundle")
    except (OSError, KeyError, ValueError, plistlib.InvalidFileException) as exc:
        raise UpdateError(Text("Move CartoVox to Applications to get updates.")) from exc
    return bundle


def _environment():
    env = os.environ.copy()
    env.pop(READY_ENV, None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _windows_shared_install(executable):
    """Match the running copy to the machine registration written by NSIS."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\CartoVox", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
            directory, _ = winreg.QueryValueEx(key, "InstallDirectory")
    except FileNotFoundError:
        return False
    return Path(executable).parent.resolve() == Path(directory).resolve()


def windows_handoff(installer, executable, digest, wait_pid, *, all_users=False):
    """The command waits, verifies the file again, then runs NSIS silently."""
    def quoted(value):
        return "'" + str(value).replace("'", "''") + "'"

    setup_options = "-ArgumentList '/AllUsers /S' -Verb RunAs" if all_users else "-ArgumentList '/S'"
    command = (
        "$ErrorActionPreference = 'Stop'; "
        f"$parent = Get-Process -Id {int(wait_pid)} -ErrorAction SilentlyContinue; "
        "if ($parent) { Wait-Process -InputObject $parent -ErrorAction Stop }; "
        f"$installer = {quoted(installer)}; "
        f"if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ine {quoted(digest)}) {{ exit 1 }}; "
        f"$exitCode = (Start-Process -FilePath $installer {setup_options} -PassThru -Wait).ExitCode; "
        f"if ($exitCode -eq 0) {{ Start-Process -FilePath {quoted(executable)} }}; exit $exitCode"
    )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    powershell = (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
                  / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    return [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def start_handoff(plan, executable=sys.executable):
    """Start once the native close path has saved documents and stopped the service."""
    if sys.platform == "win32":
        asset = plan.release.assets["windows-x64"]
        verify_asset(plan.archive, asset)
        return subprocess.Popen(
            windows_handoff(plan.archive, executable, asset.sha256, os.getpid(),
                            all_users=_windows_shared_install(executable)),
            env=_environment(), creationflags=subprocess.CREATE_NO_WINDOW,
        )
    if sys.platform.startswith("linux"):
        from desktop.linux_update import start_linux_handoff

        return start_linux_handoff(plan, executable)
    if sys.platform != "darwin":
        raise UpdateError(Text("Install this update from the release page."))
    mac_bundle(executable)
    folder = plan.data_dir / "updates"
    handoff = folder / "apply.json"
    atomic_write_json(handoff, {
        "manifest": base64.b64encode(plan.release.manifest).decode("ascii"),
        "archive": str(plan.archive), "parent": os.getpid(),
    })
    return subprocess.Popen(
        [str(executable), APPLY_FLAG, str(handoff)], env=_environment(),
        start_new_session=True, stdin=subprocess.DEVNULL,
    )


def _unpack_app(archive, folder, version):
    """Extract ordinary files and in-bundle links, then check the bundle identity."""
    with zipfile.ZipFile(archive) as zipped:
        rows = zipped.infolist()
        if len(rows) > 40_000 or sum(row.file_size for row in rows) > 3 * MAX_ASSET_BYTES:
            raise ValueError("Update archive exceeds its extraction limits")
        entries = {}
        for row in rows:
            path = PurePosixPath(row.filename)
            if path.parts[:1] == ("__MACOSX",):
                continue
            if (path.is_absolute() or not path.parts or ".." in path.parts
                    or "\\" in row.filename or path in entries):
                raise ValueError("Unexpected path in the update archive")
            entries[path] = row
        roots = {path.parts[0] for path in entries}
        if len(roots) != 1 or not next(iter(roots)).endswith(".app"):
            raise ValueError("The archive must contain one application")
        app = folder / next(iter(roots))
        links = {path for path, row in entries.items() if stat.S_ISLNK(row.external_attr >> 16)}
        for path, row in entries.items():
            if any(parent in links for parent in path.parents):
                raise ValueError("Archive entry descends through a symbolic link")
            target = folder / path
            if row.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            elif path not in links:
                mode = row.external_attr >> 16
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                    raise ValueError("Unexpected archive entry type")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(row) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                target.chmod((mode & 0o777) or 0o644)
        for path in links:
            row = entries[path]
            if row.file_size > 4096:
                raise ValueError("Invalid symbolic link in the update")
            destination = zipped.read(row).decode("utf-8")
            if not destination or PurePosixPath(destination).is_absolute() or "\\" in destination:
                raise ValueError("Invalid symbolic link in the update")
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(destination)
        for path in links:
            if not (folder / path).resolve().is_relative_to(app.resolve()):
                raise ValueError("Symbolic link leaves the application")
    with (app / "Contents" / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    entry = info["CFBundleExecutable"]
    if (info["CFBundleIdentifier"] != APP_BUNDLE_ID or not same_version(info["CFBundleShortVersionString"], version)
            or Path(entry).name != entry or not os.access(app / "Contents" / "MacOS" / entry, os.X_OK)):
        raise ValueError("The application does not match the verified release")
    return app, entry


def _swap_bundles(current: Path, staged: Path):
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(current), os.fsencode(staged), RENAME_SWAP):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _parent_exit(pid):
    deadline = time.monotonic() + HELPER_WAIT_SECONDS
    while time.monotonic() < deadline:
        if not process_alive(pid):
            return
        time.sleep(0.1)
    raise TimeoutError("The previous application did not exit")


def mark_launched(data_dir):
    with _ready_lock:
        nonce = os.environ.get(READY_ENV, "")
        if len(nonce) == 32 and all(char in "0123456789abcdef" for char in nonce):
            atomic_write_json(Path(data_dir) / "updates" / READY_NAME,
                              {"nonce": nonce, "version": APP_VERSION})
            os.environ.pop(READY_ENV, None)


def _await_launch(process, ready, nonce, version):
    deadline = time.monotonic() + HELPER_WAIT_SECONDS
    while True:
        # The licence page is a completed launch even if the person then
        # declines it and exits before this helper reads the receipt.
        exited = process.poll() is not None
        try:
            entered = json.loads(ready.read_bytes())
        except (OSError, ValueError):
            entered = {}
        if (isinstance(entered, dict) and set(entered) == {"nonce", "version"}
                and entered["nonce"] == nonce and same_version(entered["version"], version)):
            return True
        if exited or time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def apply_mac_update(handoff, data_dir, source, executable=sys.executable):
    """Entry point of the old frozen executable, run in a detached process."""
    folder = Path(data_dir) / "updates"
    handoff = Path(handoff)
    relaunch = None
    launched = False
    try:
        if handoff != folder / "apply.json" or folder.is_symlink() or handoff.is_symlink():
            raise ValueError("Unexpected handoff file")
        with handoff.open("rb") as stream:
            plan = json.loads(stream.read(128 * 1024))
        handoff.unlink()
        bundle = mac_bundle(executable)
        pid = plan["parent"]
        if type(pid) is not int or pid <= 1 or pid == os.getpid():
            raise ValueError("Invalid handoff process")
        _parent_exit(pid)
        relaunch = str(executable)
        release = verify_manifest(base64.b64decode(plan["manifest"], validate=True), source)
        if not version_parts(release.minimum_version) <= version_parts(APP_VERSION) < version_parts(release.version):
            raise ValueError("This application cannot install that release")
        asset = release.assets["macos-arm64-update"]
        archive = folder / release.version / asset.name
        if archive != Path(plan["archive"]) or archive.parent.is_symlink():
            raise ValueError("Unexpected archive path")
        verify_asset(archive, asset)
        ready = folder / READY_NAME
        ready.unlink(missing_ok=True)
        nonce = uuid4().hex
        staging = Path(mkdtemp(prefix=".cartovox-update-", dir=bundle.parent))
        keep_backup = False
        try:
            staged, entry = _unpack_app(archive, staging, release.version)
            _swap_bundles(bundle, staged)
            keep_backup = True
            relaunch = None
            try:
                env = _environment()
                env[READY_ENV] = nonce
                process = subprocess.Popen([str(bundle / "Contents" / "MacOS" / entry)],
                                           env=env, start_new_session=True)
                if not _await_launch(process, ready, nonce, release.version):
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                    raise RuntimeError("The updated application did not start")
            except (OSError, RuntimeError):
                _swap_bundles(bundle, staged)
                keep_backup = False
                relaunch = str(executable)
                raise
            keep_backup = False
            launched = True
        finally:
            if not keep_backup:
                shutil.rmtree(staging, ignore_errors=True)
        ready.unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, zipfile.BadZipFile):
        logging.getLogger("cartovox.desktop").exception("The desktop update did not finish")
        if relaunch is not None:
            try:
                atomic_write_json(folder / "failed.json", {"version": APP_VERSION})
                subprocess.Popen([relaunch], env=_environment(), start_new_session=True)
            except OSError:
                logging.getLogger("cartovox.desktop").exception("Could not reopen the previous version")
        if launched:
            # Cleanup errors after a healthy launch leave the new app running.
            return 0
        return 1
    return 0
