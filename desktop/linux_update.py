"""Install a verified update on Linux.

The .deb copy under /opt/cartovox belongs to the system, so the package goes
to apt-get behind one administrator prompt (pkexec), and to the desktop's own
software installer when that prompt is missing or cancelled. A portable copy
belongs to the author: it replaces its own folder, the way the Mac app
replaces its bundle, and puts the old folder back if the new one does not
start.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
from tempfile import mkdtemp
from uuid import uuid4

from desktop.update_install import (
    APPLY_FLAG, READY_ENV, READY_NAME, _await_launch, _environment, _parent_exit,
)
from desktop.update_manifest import (
    MAX_ASSET_BYTES, UpdateError, same_version, verify_asset, verify_manifest, version_parts,
)
from desktop.version import APP_DISPLAY_NAME, APP_VERSION
from world.manifest import atomic_write_json, read_json
from world.ui_text import Text
from world.windows_safe import rename_path


DEB_ROOT = Path("/opt/cartovox")
DEB_PACKAGE = "cartovox"
DPKG_INFO = Path("/var/lib/dpkg/info")
PORTABLE_LAUNCHER = "run-cartovox"
BUILD_RECORD = Path("_internal") / "build-provenance" / "build-record.json"
# The archive, its unpacked copy and room to spare, beside the old folder.
SPACE_FACTOR = 2.5
STAGING_PREFIX = ".cartovox-update-"
HANDED_NAME = "handed.json"
LEFTOVER_NAME = "leftover.json"
DEB_HELPER_NAME = "install-deb.sh"

UNWRITABLE_MESSAGE = ("CartoVox cannot update itself in this folder. Move the CartoVox folder somewhere "
                      "you can change, or install this update from the release page.")
SPACE_MESSAGE = ("There is not enough free disk space to update CartoVox. Free up some space beside "
                 "the CartoVox folder and try again.")
HANDED_MESSAGE = "CartoVox reopened this version. Your system’s software installer will finish the update."

# Run by /bin/sh, not by the frozen app: apt-get replaces the files under
# /opt/cartovox while it works, and the old interpreter loads its modules
# from there lazily. Only apt-get runs as root.
DEB_HELPER = r"""#!/bin/sh
# Install a verified CartoVox .deb once the app has closed, then reopen it.
# Arguments: the app's process id, the package, its SHA-256, the updates
# folder, the running version and the executable to reopen.
set -u

parent=$1
package=$2
digest=$3
folder=$4
running=$5
app=$6

log() {
    printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$1" >>"$folder/install-deb.log"
}

# What the reopened app says: failed.json or handed.json.
note() {
    printf '{"version": "%s"}\n' "$running" >"$folder/$1.part" && mv -f "$folder/$1.part" "$folder/$1"
}

reopen() {
    PYINSTALLER_RESET_ENVIRONMENT=1 "$app" </dev/null >/dev/null 2>&1 &
}

# Whether the software installer took the package. An opener still running
# after ten seconds has opened it in the foreground.
handed() {
    "$@" "$package" </dev/null >/dev/null 2>&1 &
    opener=$!
    tries=0
    while kill -0 "$opener" 2>/dev/null; do
        if [ "$tries" -ge 10 ]; then
            return 0
        fi
        sleep 1
        tries=$((tries + 1))
    done
    wait "$opener"
}

waited=0
while kill -0 "$parent" 2>/dev/null; do
    if [ "$waited" -ge 60 ]; then
        log "CartoVox did not close; nothing was installed"
        exit 1
    fi
    sleep 1
    waited=$((waited + 1))
done

actual=$(sha256sum "$package" 2>/dev/null | cut -d ' ' -f 1)
if [ "$actual" != "$digest" ]; then
    log "The package does not match the verified release"
    note failed.json
    reopen
    exit 1
fi

outcome=handed
pkexec=$(command -v pkexec) || pkexec=
apt=$(command -v apt-get) || apt=
if [ -n "$pkexec" ] && [ -n "$apt" ]; then
    "$pkexec" "$apt" install -y --allow-downgrades=no "$package" </dev/null >>"$folder/install-deb.log" 2>&1
    status=$?
    case $status in
        0) outcome=installed ;;
        126 | 127) log "The administrator prompt was cancelled or is unavailable ($status)" ;;
        *)
            outcome=failed
            log "apt-get stopped with status $status"
            ;;
    esac
else
    log "pkexec or apt-get is missing"
fi

if [ "$outcome" = handed ]; then
    if command -v xdg-open >/dev/null 2>&1 && handed xdg-open; then
        log "Handed the package to the software installer"
    elif command -v gio >/dev/null 2>&1 && handed gio open; then
        log "Handed the package to the software installer"
    else
        log "No software installer took the package"
        outcome=failed
    fi
fi

case $outcome in
    installed) log "Installed" ;;
    handed) note handed.json ;;
    failed) note failed.json ;;
esac
reopen
"""


@dataclass(frozen=True)
class LinuxInstall:
    """How this frozen Linux copy got here, and so how it updates."""

    kind: str  # "deb" or "portable"
    root: Path
    executable: Path
    pkexec: str | None = None

    @property
    def asset_key(self):
        return "linux-x64-deb" if self.kind == "deb" else "linux-x64-portable"

    def refusal(self, size=0):
        """Why the portable folder cannot be replaced, or None."""
        if self.kind != "portable":
            return None
        try:
            parent = self.root.parent
            writable = (not self.root.is_symlink() and os.access(self.root, os.W_OK)
                        and os.access(parent, os.W_OK)
                        and not os.statvfs(parent).f_flag & os.ST_RDONLY)
            if not writable:
                return Text(UNWRITABLE_MESSAGE)
            if size and shutil.disk_usage(parent).free < SPACE_FACTOR * size:
                return Text(SPACE_MESSAGE)
        except OSError:
            return Text(UNWRITABLE_MESSAGE)
        return None


def system_environment():
    """The environment for system tools: without the bundle's libraries,
    which would otherwise load in place of the system's own."""
    env = _environment()
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        env["LD_LIBRARY_PATH"] = original
    else:
        bundle = Path(sys.executable).absolute().parent
        kept = [entry for entry in env.get("LD_LIBRARY_PATH", "").split(os.pathsep)
                if entry and not Path(entry).absolute().is_relative_to(bundle)]
        if kept:
            env["LD_LIBRARY_PATH"] = os.pathsep.join(kept)
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def _dpkg_owner(path):
    """The package dpkg says installed this file, or None. Its file list is
    read first: that is the answer dpkg-query gives, without a process."""
    for listing in (DPKG_INFO / f"{DEB_PACKAGE}.list", DPKG_INFO / f"{DEB_PACKAGE}:amd64.list"):
        try:
            if str(path) in listing.read_text(encoding="utf-8", errors="replace").splitlines():
                return DEB_PACKAGE
        except OSError:
            continue
    try:
        found = subprocess.run(["dpkg-query", "-S", str(path)], capture_output=True, text=True,
                               timeout=10, env=system_environment(), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if found.returncode != 0:
        return None
    for line in found.stdout.splitlines():
        package, _, where = line.partition(": ")
        if where.strip() == str(path):
            return package.split(":")[0].strip()
    return None


def detect_install(executable=None, *, frozen=None, owner=_dpkg_owner, which=shutil.which):
    """The .deb under /opt/cartovox, a portable folder, or None (a source
    checkout or a layout CartoVox did not ship)."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return None
    entry = Path(executable or sys.executable).absolute()
    if entry == DEB_ROOT / APP_DISPLAY_NAME:
        if owner(entry) != DEB_PACKAGE:
            return None
        return LinuxInstall("deb", DEB_ROOT, entry, which("pkexec"))
    root = entry.parent.parent
    if (entry.name == APP_DISPLAY_NAME and entry.parent.name == APP_DISPLAY_NAME
            and not entry.is_relative_to(DEB_ROOT) and (root / PORTABLE_LAUNCHER).is_file()):
        return LinuxInstall("portable", root, entry)
    return None


def start_linux_handoff(plan, executable=sys.executable):
    """Start the helper once the app has saved and stopped; it waits for
    this process to exit."""
    install = detect_install(executable)
    if install is None:
        raise UpdateError(Text("Install this update from the release page."))
    asset = plan.release.assets[install.asset_key]
    verify_asset(plan.archive, asset)
    folder = plan.data_dir / "updates"
    if folder.is_symlink():
        raise OSError("The updates directory is a symbolic link")
    for stale in ("failed.json", HANDED_NAME):
        (folder / stale).unlink(missing_ok=True)
    if install.kind == "deb":
        script = folder / DEB_HELPER_NAME
        script.unlink(missing_ok=True)
        with os.fdopen(os.open(script, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), "w", encoding="utf-8") as stream:
            stream.write(DEB_HELPER)
        return subprocess.Popen(
            ["/bin/sh", str(script), str(os.getpid()), str(plan.archive), asset.sha256,
             str(folder), APP_VERSION, str(install.executable)],
            env=system_environment(), start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    refusal = install.refusal(asset.size)
    if refusal is not None:
        raise UpdateError(refusal)
    handoff = folder / "apply.json"
    atomic_write_json(handoff, {
        "manifest": base64.b64encode(plan.release.manifest).decode("ascii"),
        "archive": str(plan.archive), "parent": os.getpid(),
    })
    return subprocess.Popen(
        [str(executable), APPLY_FLAG, str(handoff)], env=_environment(),
        start_new_session=True, stdin=subprocess.DEVNULL,
    )


def _is_release(application, version):
    """The build record names CartoVox at this release, in either spelling (1.3 or 1.3.0)."""
    return (isinstance(application, dict) and set(application) == {"name", "version"}
            and application["name"] == APP_DISPLAY_NAME and same_version(application["version"], version))


def _unpack_portable(archive, folder, version):
    """Extract ordinary files, folders and in-folder links, then check the
    folder is a portable CartoVox of exactly this version."""
    with tarfile.open(archive, "r:gz") as packed:
        rows = packed.getmembers()
        if len(rows) > 40_000 or sum(row.size for row in rows) > 3 * MAX_ASSET_BYTES:
            raise ValueError("Update archive exceeds its extraction limits")
        entries = {}
        for row in rows:
            path = PurePosixPath(row.name)
            if (path.is_absolute() or not path.parts or ".." in path.parts
                    or "\\" in row.name or path in entries):
                raise ValueError("Unexpected path in the update archive")
            if not (row.isreg() or row.isdir() or row.issym()):
                raise ValueError("Unexpected archive entry type")
            entries[path] = row
        roots = {path.parts[0] for path in entries}
        if len(roots) != 1 or not entries.get(PurePosixPath(next(iter(roots))), tarfile.TarInfo()).isdir():
            raise ValueError("The archive must contain one CartoVox folder")
        top = folder / next(iter(roots))
        links = {path for path, row in entries.items() if row.issym()}
        for path, row in entries.items():
            if any(parent in links for parent in path.parents):
                raise ValueError("Archive entry descends through a symbolic link")
            if path in links:
                target = PurePosixPath(row.linkname)
                if not row.linkname or target.is_absolute() or "\\" in row.linkname:
                    raise ValueError("Invalid symbolic link in the update")
        # The data filter refuses links out of the folder and drops setuid
        # bits; the check below keeps links inside the application itself.
        packed.extractall(folder, members=rows, filter="data")
        for path in links:
            if not (folder / path).resolve().is_relative_to(top.resolve()):
                raise ValueError("Symbolic link leaves the application")
    entry = top / APP_DISPLAY_NAME / APP_DISPLAY_NAME
    try:
        record = json.loads((top / APP_DISPLAY_NAME / BUILD_RECORD).read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError("The application does not match the verified release") from exc
    if (not isinstance(record, dict) or not _is_release(record.get("application"), version)
            or entry.is_symlink() or not entry.is_file() or not os.access(entry, os.X_OK)
            or not (top / PORTABLE_LAUNCHER).is_file()):
        raise ValueError("The application does not match the verified release")
    return top


def _clear_stale_staging(parent):
    """Folders an interrupted update left beside the app. Only one helper
    runs at a time, and only after the app has closed."""
    for stale in parent.glob(STAGING_PREFIX + "*"):
        if stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale, ignore_errors=True)


def _swap_in(root, staged, previous):
    rename_path(root, previous)
    try:
        rename_path(staged, root)
    except OSError:
        rename_path(previous, root)
        raise


def _swap_back(root, staged, previous):
    rename_path(root, staged)
    rename_path(previous, root)


def apply_portable_update(handoff, data_dir, source, executable=sys.executable):
    """Entry point of the old frozen executable, run in a detached process."""
    log = logging.getLogger("cartovox.desktop")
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
        install = detect_install(executable)
        if install is None or install.kind != "portable":
            raise ValueError("This copy of CartoVox is not a portable folder")
        root = install.root
        pid = plan["parent"]
        if type(pid) is not int or pid <= 1 or pid == os.getpid():
            raise ValueError("Invalid handoff process")
        _parent_exit(pid)
        relaunch = str(executable)
        release = verify_manifest(base64.b64decode(plan["manifest"], validate=True), source)
        if not version_parts(release.minimum_version) <= version_parts(APP_VERSION) < version_parts(release.version):
            raise ValueError("This application cannot install that release")
        asset = release.assets["linux-x64-portable"]
        archive = folder / release.version / asset.name
        if archive != Path(plan["archive"]) or archive.parent.is_symlink():
            raise ValueError("Unexpected archive path")
        verify_asset(archive, asset)
        refusal = install.refusal(asset.size)
        if refusal is not None:
            raise ValueError(str(refusal))
        ready = folder / READY_NAME
        ready.unlink(missing_ok=True)
        nonce = uuid4().hex
        _clear_stale_staging(root.parent)
        staging = Path(mkdtemp(prefix=STAGING_PREFIX, dir=root.parent))
        keep_backup = False
        try:
            staged = _unpack_portable(archive, staging, release.version)
            previous = staging / ".previous"
            _swap_in(root, staged, previous)
            keep_backup = True
            relaunch = None
            try:
                env = _environment()
                env[READY_ENV] = nonce
                process = subprocess.Popen([str(root / APP_DISPLAY_NAME / APP_DISPLAY_NAME)],
                                           env=env, start_new_session=True, stdin=subprocess.DEVNULL)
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
                _swap_back(root, staged, previous)
                keep_backup = False
                relaunch = str(executable)
                raise
            # The new app is running. The old folder goes now, and, if this
            # helper is stopped before it finishes, at the next launch.
            atomic_write_json(folder / LEFTOVER_NAME, {"path": str(staging)})
            keep_backup = False
            launched = True
        finally:
            if not keep_backup:
                shutil.rmtree(staging, ignore_errors=True)
        (folder / LEFTOVER_NAME).unlink(missing_ok=True)
        ready.unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, tarfile.TarError):
        log.exception("The desktop update did not finish")
        if relaunch is not None:
            try:
                atomic_write_json(folder / "failed.json", {"version": APP_VERSION})
                subprocess.Popen([relaunch], env=_environment(), start_new_session=True,
                                 stdin=subprocess.DEVNULL)
            except OSError:
                log.exception("Could not reopen the previous version")
        if launched:
            return 0
        return 1
    return 0


def after_launch(data_dir, install):
    """A healthy launch: remove what an update left behind. The downloads of
    versions this app has reached, and a portable folder's old copy."""
    folder = Path(data_dir) / "updates"
    if folder.is_symlink() or not folder.is_dir():
        return
    for download in folder.iterdir():
        try:
            reached = version_parts(download.name) <= version_parts(APP_VERSION)
        except UpdateError:
            continue
        if reached and download.is_dir() and not download.is_symlink():
            shutil.rmtree(download, ignore_errors=True)
    leftover = read_json(folder / LEFTOVER_NAME, {})
    path = Path(leftover.get("path", "")) if isinstance(leftover, dict) else Path()
    if (install is not None and install.kind == "portable" and path.name.startswith(STAGING_PREFIX)
            and path.parent == install.root.parent and path.is_dir() and not path.is_symlink()):
        shutil.rmtree(path, ignore_errors=True)
    if leftover:
        (folder / LEFTOVER_NAME).unlink(missing_ok=True)


def handed_message(folder, version=APP_VERSION):
    """The note the .deb helper left when the software installer took over."""
    path = Path(folder) / HANDED_NAME
    if read_json(path, {}) != {"version": version}:
        return None
    path.unlink(missing_ok=True)
    return Text(HANDED_MESSAGE)
