"""Local preferences and background work for signed desktop updates."""

from __future__ import annotations

import http.client
import logging
import math
import platform
from pathlib import Path
import sys
import threading
import time

from desktop.linux_update import detect_install, handed_message
from desktop.update_install import InstallPlan, mac_bundle
from desktop.update_manifest import (
    PROOF_RELEASE_ORIGIN, ReleaseSource, UpdateError, download, read_release, verify_asset, version_parts,
)
from desktop.version import APP_VERSION
from world.manifest import atomic_write_json, read_json
from world.ui_text import Text


CHECK_INTERVAL = 24 * 60 * 60
LINUX_ASSETS = {"linux-x64-deb", "linux-x64-portable"}


def platform_asset(system=None, machine=None, executable=None):
    system = system or sys.platform
    machine = (machine or platform.machine()).lower()
    if system == "darwin" and machine in {"arm64", "aarch64"}:
        return "macos-arm64-update"
    if machine in {"x86_64", "amd64"}:
        if system == "win32":
            return "windows-x64"
        if system.startswith("linux"):
            where = Path(executable or sys.executable)
            # The mounted AppImage updates by replacing the single file. Older
            # clients require the signed manifest's existing set of asset keys.
            if where.parts[-4:] == ("usr", "lib", "cartovox", "CartoVox") and (where.parents[3] / "AppRun").is_file():
                return None
            return "linux-x64-deb" if where.is_relative_to("/opt/cartovox") else "linux-x64-portable"
    return None


class DesktopUpdates:
    def __init__(self, data_dir, *, idle, version=APP_VERSION, asset_key=None, source=None, install=None):
        self.data_dir = Path(data_dir).absolute()
        self.folder = self.data_dir / "updates"
        self.asset_key = asset_key or platform_asset()
        # Linux: the .deb or portable folder this copy runs from, which
        # decides whether it can install an update itself. Found on first use.
        self._install = install
        self._detect = install is None and asset_key is None and self.asset_key in LINUX_ASSETS
        self.idle = idle
        self.version = version
        self.source = source or ReleaseSource(PROOF_RELEASE_ORIGIN)
        self.lock = threading.RLock()
        loaded = read_json(self.folder / "preferences.json", {}) or {}
        self.prefs = loaded if isinstance(loaded, dict) else {}
        self.release = None
        # The release the author skipped this session, so Install it anyway
        # needs no second check.
        self.skipped_release = None
        self.archive = None
        self.phase = "idle"
        self.download_blocked = False
        self.manual = False
        self.received = 0
        self.message = None
        self.cancel_wait = threading.Event()
        failure_path = self.folder / "failed.json"
        if read_json(failure_path, {}) == {"version": version}:
            self.phase = "error"
            self.message = Text("The update did not finish. CartoVox reopened the previous version.")
            self.prefs = {**self.prefs, "checked_at": time.time()}
            failure_path.unlink(missing_ok=True)
        else:
            handed = handed_message(self.folder, version)
            if handed is not None:
                self.phase, self.message = "error", handed
                self.prefs = {**self.prefs, "checked_at": time.time()}

    @property
    def install(self):
        with self.lock:
            if self._detect:
                self._detect = False
                self._install = detect_install()
            found = self._install
        return found if found is not None and found.asset_key == self.asset_key else None

    @property
    def automatic(self):
        # Off unless the author turns it on: 1.3.1 is the last release from
        # the original author, so there is no feed to check by default. A
        # fork that publishes its own signed releases points REPOSITORY and
        # PUBLIC_KEY in desktop/update_manifest.py at its own feed.
        return self.prefs.get("automatic") is True

    @property
    def can_restart(self):
        return (self.release is not None
                and (self.asset_key in {"macos-arm64-update", "windows-x64"} or self._linux_installs())
                and version_parts(self.version) >= version_parts(self.release.minimum_version))

    def _linux_installs(self):
        """A .deb with pkexec for the one administrator prompt, or a
        portable folder CartoVox may replace."""
        install = self.install
        if install is None:
            return False
        return install.pkexec is not None if install.kind == "deb" else install.refusal() is None

    def _linux_refusal(self):
        """Why a portable folder cannot take this update, said on the offer."""
        if self.install is None or self.release is None or self.phase not in {"offer", "error"}:
            return None
        return self.install.refusal()

    @property
    def skipped(self):
        """The version the author skipped, while it is still newer than this one."""
        version = self.prefs.get("skipped")
        try:
            return version if version_parts(version) > version_parts(self.version) else None
        except UpdateError:
            return None

    def snapshot(self):
        with self.lock:
            release = self.release
            asset = release.assets[self.asset_key] if release else None
            refusal = self._linux_refusal()
            message = self.message or refusal
            return {
                "available": self.asset_key is not None, "automatic": self.automatic,
                "phase": self.phase, "manual": self.manual, "running_version": self.version,
                "checked_at": self.prefs.get("checked_at"),
                "version": release.version if release else None,
                "received": self.received, "size": asset.size if asset else 0,
                "can_restart": self.can_restart, "message": message.message() if message else None,
                "downloaded": self.archive is not None, "skipped": self.skipped,
                "can_download": not self.download_blocked and refusal is None and (
                    self.asset_key not in {"macos-arm64-update", "windows-x64"} or self.can_restart),
            }

    def _save(self, drop=(), **changes):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.folder.is_symlink():
            raise OSError("The updates directory is a symbolic link")
        updated = {key: value for key, value in {**self.prefs, **changes}.items() if key not in drop}
        atomic_write_json(self.folder / "preferences.json", updated)
        self.prefs = updated

    def _forget_skip(self):
        self.skipped_release = None
        if "skipped" in self.prefs:
            self._save(drop={"skipped"})

    def set_automatic(self, enabled):
        with self.lock:
            self._save(automatic=enabled is True)
            return self.snapshot()

    def check(self, *, manual=False):
        with self.lock:
            if self.asset_key is None or self.phase in {"checking", "waiting", "downloading", "saving", "closing"}:
                return self.snapshot()
            last = self.prefs.get("checked_at")
            now = time.time()
            recent = (type(last) in {int, float} and math.isfinite(last) and 0 <= now - last < CHECK_INTERVAL)
            if not manual and (not self.automatic or recent):
                return self.snapshot()
            # A check the author asks for is them asking for the skipped
            # version again too.
            if manual:
                self._forget_skip()
            self._save(checked_at=now)
            self.release = self.archive = None
            self.download_blocked = False
            self.phase, self.manual, self.message = "checking", manual, None
            threading.Thread(target=self._check, args=(manual,), daemon=True, name="cartovox-update-check").start()
            return self.snapshot()

    def _check(self, manual):
        phase, release, message = "idle", None, None
        try:
            candidate = read_release(self.source)
            if version_parts(candidate.version) > version_parts(self.version):
                skipped = candidate.version == self.prefs.get("skipped")
                if not skipped or manual:
                    phase, release = "offer", candidate
            elif manual:
                phase = "current"
        except UpdateError as exc:
            logging.getLogger("cartovox.desktop").warning("Update announcement refused: %s", exc)
            if manual:
                phase, message = "error", exc.args[0]
        except (ImportError, OSError, http.client.HTTPException):
            if manual:
                phase, message = "error", Text("CartoVox could not check for updates. Try again later.")
        with self.lock:
            if manual or self.automatic:
                self.phase, self.release, self.message = phase, release, message
                # A newer release than the skipped one comes with no skip.
                if release is not None and self.prefs.get("skipped") not in (None, release.version):
                    self._forget_skip()
            else:
                self.phase = "idle"

    def dismiss(self, *, skip=False):
        with self.lock:
            if self.release and self.phase in {"offer", "error", "ready"}:
                if skip:
                    self._save(skipped=self.release.version)
                    self.skipped_release = self.release
                self.phase = "idle"
                self.release = self.archive = None
                self.message = None
            return self.snapshot()

    def unskip(self):
        """Stop skipping: offer the skipped version again, from this
        session's copy when there is one, otherwise from a fresh check."""
        with self.lock:
            if self.skipped is None:
                return self.snapshot()
            held = self.skipped_release
            if self.phase in {"checking", "waiting", "downloading", "saving", "closing"}:
                return self.snapshot()
            if held is not None and held.version == self.prefs.get("skipped"):
                self._forget_skip()
                self.release, self.archive, self.message = held, None, None
                self.phase, self.manual = "offer", True
                return self.snapshot()
        return self.check(manual=True)

    def cancel_waiting(self):
        with self.lock:
            if self.phase == "waiting":
                self.cancel_wait.set()
        return self.snapshot()

    def begin_download(self):
        with self.lock:
            if self.release is None or self.download_blocked or self.phase not in {"offer", "error"}:
                return self.snapshot()
            if not self.can_restart and self.asset_key in {"macos-arm64-update", "windows-x64"}:
                self.message = Text("Install this update from the release page.")
                self.phase = "error"
                return self.snapshot()
            if self.asset_key == "macos-arm64-update":
                try:
                    mac_bundle(sys.executable)
                except UpdateError as exc:
                    self.download_blocked = True
                    self.phase, self.message = "error", exc.args[0]
                    return self.snapshot()
            if self.install is not None and self.can_restart:
                refusal = self.install.refusal(self.release.assets[self.asset_key].size)
                if refusal is not None:
                    self.phase, self.message = "error", refusal
                    return self.snapshot()
            self.phase, self.message, self.received = "waiting", None, 0
            self.cancel_wait.clear()
            threading.Thread(target=self._download, args=(self.release,), daemon=True,
                             name="cartovox-update-download").start()
            return self.snapshot()

    def _progress(self, received):
        with self.lock:
            self.received = received

    def _download(self, release):
        try:
            while not self.idle():
                if self.cancel_wait.wait(0.5):
                    with self.lock:
                        self.phase = "offer"
                    return
            with self.lock:
                if self.cancel_wait.is_set():
                    self.phase = "offer"
                    return
                self.phase = "downloading"
            folder = self.folder / release.version
            if self.folder.is_symlink() or folder.is_symlink():
                raise OSError("The updates directory is a symbolic link")
            archive = download(self.source, release.assets[self.asset_key], folder, progress=self._progress)
            with self.lock:
                self.archive, self.phase = archive, "ready"
        except UpdateError as exc:
            with self.lock:
                self.phase, self.message = "error", exc.args[0]
        except (OSError, http.client.HTTPException):
            with self.lock:
                self.phase = "error"
                self.message = Text("The download was interrupted. Try again to continue.")

    def request_restart(self):
        with self.lock:
            if self.phase != "ready" or not self.can_restart or self.archive is None:
                return False
            self.phase, self.message = "saving", None
            return True

    def install_plan(self):
        with self.lock:
            if self.phase != "saving":
                return None
            if not self.idle():
                self.phase = "ready"
                self.message = Text("CartoVox will wait for your current work to finish.")
                return None
            try:
                verify_asset(self.archive, self.release.assets[self.asset_key])
            except UpdateError as exc:
                self.phase, self.message, self.archive = "error", exc.args[0], None
                return None
            self.phase, self.message = "closing", None
            return InstallPlan(self.archive, self.release, self.source, self.data_dir)

    def stay_open(self):
        with self.lock:
            self.phase = "ready"
            self.message = Text("Finish or save your work before restarting to update.")

    def action_failed(self):
        with self.lock:
            self.message = Text("CartoVox could not complete the update action. Try again.")
            return self.snapshot()
