"""Native CartoVox entry point.

Development:
    python3 -m desktop.launcher

The eventual PyInstaller executables use ``main`` as their GUI entry point.
"""

from __future__ import annotations

import atexit
import html
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

from desktop.api import DesktopApi, FEEDBACK_URL, _open_folder
from desktop.lifecycle import (
    AlreadyRunningError,
    DesktopSession,
    LOGGER_NAME,
    WORKER_ENV,
    is_worker_process,
    configure_logging,
    run_server_worker,
    worker_command,
)
from desktop.downloads import install as install_save_dialogs
from desktop import app_menu, startup_watch, window_geometry
from desktop.shell import Handoff, project_paths
from desktop.linux_update import apply_portable_update, system_environment
from desktop.update_install import APPLY_FLAG, apply_mac_update, start_handoff
from desktop.update_manifest import PROOF_RELEASE_ORIGIN, ReleaseSource, verify_frozen_crypto
from desktop.licence_gate import (
    eula_text,
    licence_accepted,
    licence_gate_required,
    licence_html,
    record_acceptance,
)
from desktop.version import APP_DISPLAY_NAME, APP_VERSION, RELEASE_NAME
from world import windows_safe


APP_TITLE = APP_DISPLAY_NAME
# The window title bar reads the app and its version ("CartoVox 1.0.1") and
# nothing else: no world, workspace or build progress (owner, 1.0.1).
WINDOW_TITLE = RELEASE_NAME
#: Held while the app runs, so the Windows installer can tell it is open
#: whatever its window is called (cartovox.nsi checks for it).
RUNNING_MUTEX = "Local\\CartoVoxRunning"
RELEASE_NUMBER = RELEASE_NAME.removeprefix(APP_TITLE).strip() or RELEASE_NAME
#: What ``main`` returns when the author pressed Try again on the startup
#: problem page. The process relaunches itself only after ``main`` has
#: stopped its session and released the single-instance lock.
RELAUNCH_EXIT_CODE = 75


def _debug_enabled() -> bool:
    value = os.environ.get("CARTOVOX_DESKTOP_DEBUG", "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _smoke_test_seconds() -> float | None:
    """Return the bounded headless runtime-smoke duration requested by CI."""
    value = os.environ.get("CARTOVOX_DESKTOP_SMOKE_SECONDS", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError as exc:
        raise ValueError(
            "CARTOVOX_DESKTOP_SMOKE_SECONDS must be a number"
        ) from exc
    if not 1.0 <= seconds <= 120.0:
        raise ValueError(
            "CARTOVOX_DESKTOP_SMOKE_SECONDS must be between 1 and 120"
        )
    return seconds


#: Overrides the Qt Quick renderer CartoVox picks on Linux, for diagnosis.
LINUX_RHI_ENV = "CARTOVOX_QSG_RHI_BACKEND"


#: The Chromium feature Qt WebEngine must never turn on under CartoVox.
LINUX_CHROMIUM_NO_VULKAN = "Vulkan"
#: Where the NVIDIA proprietary driver announces itself once it is loaded.
NVIDIA_DRIVER_FILE = Path("/proc/driver/nvidia/version")
#: X11 first, then Wayland if XWayland cannot be reached after all.
LINUX_XWAYLAND_PLATFORM = "xcb;wayland"


def _disable_chromium_feature(environ, feature: str) -> None:
    """Add ``feature`` to the ``--disable-features=`` list in Qt WebEngine's
    Chromium switches, keeping every other switch and feature already there.
    Chromium reads one such list, so it is joined rather than repeated."""
    key = startup_watch.QTWEBENGINE_FLAGS_ENV
    words = str(environ.get(key, "")).split()
    prefix = "--disable-features="
    for index, word in enumerate(words):
        if word.startswith(prefix):
            features = [name for name in word[len(prefix):].split(",") if name]
            if feature not in features:
                words[index] = prefix + ",".join(features + [feature])
            break
    else:
        words.append(prefix + feature)
    environ[key] = " ".join(words)


def _nvidia_on_wayland(environ) -> bool:
    """A Wayland session on the NVIDIA driver with XWayland to fall back on."""
    wayland = bool(environ.get("WAYLAND_DISPLAY")) or environ.get("XDG_SESSION_TYPE") == "wayland"
    return wayland and bool(environ.get("DISPLAY")) and NVIDIA_DRIVER_FILE.exists()


def _linux_automatic_graphics(environ, platform: Optional[str] = None) -> str:
    """The AUTOMATIC_SAFE_GRAPHICS key for this session, or "" for none.

    Run after ``_linux_qt_environment``: the window goes through XWayland on
    the NVIDIA driver, where Qt cannot take the GPU's frames, whoever chose
    XWayland. A session the author put on native Wayland keeps the GPU.
    """
    if not (platform or sys.platform).startswith("linux"):
        return ""
    platforms = str(environ.get("QT_QPA_PLATFORM", "")).split(";")
    if platforms[0].strip() == "xcb" and _nvidia_on_wayland(environ):
        return "xwayland-nvidia"
    return ""


#: The Qt platform themes the Linux build ships (platformthemes/).
BUNDLED_QT_PLATFORM_THEMES = frozenset({"gtk3", "xdgdesktopportal"})


def _linux_file_picker_theme(environ) -> str:
    """Have Qt use the desktop picker when the session already owns a portal."""
    theme = "QT_QPA_PLATFORMTHEME"
    if environ.get(theme, "").strip() in BUNDLED_QT_PLATFORM_THEMES or environ.get(theme) == "":
        return f"{theme} was set to {environ[theme]!r}; kept"
    if theme in environ:
        # A desktop's own theme (kde, qt6ct, ...) is not in the bundled Qt, so
        # keeping it would leave Qt's bare picker: the one with no path field.
        note = f"{theme}={environ.pop(theme)!r} is not bundled; "
        return note + _linux_file_picker_theme(environ)

    address = environ.get("DBUS_SESSION_BUS_ADDRESS")
    runtime_dir = environ.get("XDG_RUNTIME_DIR")
    if not address and runtime_dir:
        socket = Path(runtime_dir) / "bus"
        if socket.is_socket():
            address = f"unix:path={quote(str(socket))}"
    if not address:
        return "No desktop session bus; using Qt's default file picker"

    # NameHasOwner asks the bus itself and does not start the portal. Qt has
    # not been imported yet, so the theme applies to WebEngine and the
    # application's open, folder, and save dialogs alike.
    try:
        reply = subprocess.run(
            ["dbus-send", f"--bus={address}", "--dest=org.freedesktop.DBus",
             "--print-reply=literal", "--reply-timeout=500", "/org/freedesktop/DBus",
             "org.freedesktop.DBus.NameHasOwner", "string:org.freedesktop.portal.Desktop"],
            capture_output=True, text=True, timeout=1, env=system_environment(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Could not check the desktop portal; using Qt's default file picker"
    if reply.returncode or reply.stdout.strip() != "boolean true":
        return "No running desktop portal found; using Qt's default file picker"

    environ[theme] = "xdgdesktopportal"
    return f"Desktop portal found; using the desktop file picker ({theme}={environ[theme]})"


def _linux_qt_environment(environ=None, platform: Optional[str] = None) -> list[str]:
    """Set the Qt and Chromium startup options CartoVox needs on Linux, and
    return one line per choice for the log (which does not exist yet).

    Qt WebEngine hands the window OpenGL textures. With Qt Quick on Vulkan
    -- some desktops export ``QSG_RHI_BACKEND=vulkan`` for every Qt app --
    the window stays black with "Backend texture is not a Vulkan texture"
    and "Compositor returned null texture" (an Arch tester on an AMD GPU).
    ``CARTOVOX_QSG_RHI_BACKEND`` still chooses another one for diagnosis.

    Chromium itself never gets Vulkan either. When GBM is unavailable it
    falls back to Vulkan, and on KDE Wayland with an NVIDIA GPU that froze
    the whole app the moment a dropdown opened (1.1.3): the dropdown is a
    separate Wayland popup surface and the two threads deadlocked. On that
    combination the window also runs through XWayland unless
    ``QT_QPA_PLATFORM`` says otherwise.
    """
    environ = os.environ if environ is None else environ
    if not (platform or sys.platform).startswith("linux"):
        return []
    notes = []
    environ["QSG_RHI_BACKEND"] = environ.get(LINUX_RHI_ENV) or "opengl"
    _disable_chromium_feature(environ, LINUX_CHROMIUM_NO_VULKAN)
    notes.append("%s is '%s'" % (startup_watch.QTWEBENGINE_FLAGS_ENV,
                                 environ[startup_watch.QTWEBENGINE_FLAGS_ENV]))
    if environ.get("QT_QPA_PLATFORM"):
        notes.append("QT_QPA_PLATFORM was set to '%s'; kept" % environ["QT_QPA_PLATFORM"])
    elif _nvidia_on_wayland(environ):
        environ["QT_QPA_PLATFORM"] = LINUX_XWAYLAND_PLATFORM
        notes.append("Wayland with the NVIDIA driver: the window runs through XWayland "
                     "(QT_QPA_PLATFORM=%s); set QT_QPA_PLATFORM=wayland to override"
                     % LINUX_XWAYLAND_PLATFORM)
    notes.append(_linux_file_picker_theme(environ))
    return notes


def _webview_start_options() -> dict:
    """Select the backend bundled by each platform build.

    Linux packages include Qt WebEngine so they do not depend on a particular
    distribution's Python GTK bindings. Windows needs WebView2 for the UI.
    """
    if sys.platform == "win32":
        return {"gui": "edgechromium"}
    return {"gui": "qt"} if sys.platform.startswith("linux") else {}


def _windows_renderer_ready(backend) -> bool:
    """Even when Edge is requested, WinForms can return its MSHTML fallback."""
    if backend.renderer != "mshtml":
        return True
    import ctypes
    import locale
    import webbrowser
    from world.ui_text import catalog

    url = "https://developer.microsoft.com/en-us/microsoft-edge/webview2/"
    logging.getLogger(LOGGER_NAME).error(
        "Windows selected MSHTML instead of WebView2. Runtime setup: %s", url)
    words = catalog(locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "en"))
    message = ("CartoVox could not open Microsoft Edge WebView2. Install or repair the Evergreen Runtime, "
               "then reopen CartoVox. Open Microsoft's download page?")
    if startup_watch.windows_yes_no(APP_TITLE, words.get(message, message) + "\n\n" + url):
        try:
            webbrowser.open(url)
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not open the WebView2 download page")
    return False


def _error_html(message: str, log_path: Optional[Path]) -> str:
    """The page shown when CartoVox cannot start, with a way forward from it.

    It used to show the message and a log path and nothing else, so the only
    way on was to find the log by hand and start the app again. The buttons
    call the small bridge in ``_StartupProblemApi``; each one says what it did.
    """
    safe_message = html.escape(message)
    log_note = ""
    log_button = ""
    if log_path is not None:
        log_note = (
            "<p class='path'>Diagnostic log:<br>"
            f"<code>{html.escape(str(log_path))}</code></p>"
        )
        log_button = ("<button type='button' data-action='open_log_folder' disabled>"
                      "Open log folder</button>")
    return f"""<!doctype html>
<html><head><meta charset='utf-8'><style>
body {{ background:#111317; color:#e9e4da; font:16px system-ui,sans-serif;
       margin:0; min-height:100vh; display:grid; place-items:center; }}
main {{ max-width:560px; padding:36px 42px; }}
h1 {{ font:600 28px Georgia,serif; color:#e9c46a; }}
p {{ line-height:1.55; color:#b7bdc9; }}
.path {{ font-size:13px; }} code {{ overflow-wrap:anywhere; color:#d7dae0; }}
.actions {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:18px; }}
button {{ font:14px system-ui,sans-serif; color:#111317; background:#e9c46a;
         border:0; padding:8px 14px; cursor:pointer; }}
button + button {{ background:#2a2e36; color:#e9e4da; }}
button:disabled {{ opacity:.5; cursor:default; }}
button:focus-visible {{ outline:2px solid #e9c46a; outline-offset:2px; }}
#status {{ min-height:1.5em; font-size:14px; }}
</style></head><body><main><h1>CartoVox could not open</h1>
<p id='message'>{safe_message}</p>{log_note}
<div class='actions'>
<button type='button' data-action='try_again' disabled>Try again</button>
<button type='button' data-action='copy_details' disabled>Copy details</button>
{log_button}
<button type='button' data-action='open_support' disabled>Ask on Discord</button>
</div>
<p id='status' role='status' aria-live='polite'></p>
</main><script>
(function () {{
  var status = document.getElementById('status');
  var buttons = document.querySelectorAll('button[data-action]');
  function selectDetails() {{
    var range = document.createRange();
    var message = document.getElementById('message');
    range.setStartBefore(message);
    range.setEndAfter(document.querySelector('.path') || message);
    var selection = window.getSelection();
    selection.removeAllRanges(); selection.addRange(range);
  }}
  function ready() {{
    for (var i = 0; i < buttons.length; i++) {{
      buttons[i].disabled = false;
      buttons[i].addEventListener('click', function (event) {{
        var action = event.currentTarget.getAttribute('data-action');
        status.textContent = action === 'try_again' ? 'Starting CartoVox again…' : '';
        // In the app's own window the page reaches these through one method.
        var api = window.pywebview.api;
        var call = api.startup_problem ? api.startup_problem(action) : api[action]();
        call.then(function (result) {{
          if (result && result.ok) {{
            status.textContent = result.message || '';
          }} else {{
            if (action === 'copy_details') selectDetails();
            status.textContent = (result && result.error) || 'That did not work.';
          }}
        }});
      }});
    }}
  }}
  if (window.pywebview && window.pywebview.api) ready();
  else window.addEventListener('pywebviewready', ready);
}})();
</script></body></html>"""


def _set_clipboard_text(text: str) -> None:
    """Put text on the system clipboard using only what each OS ships."""
    if os.name == "nt":
        commands = [(["clip"], text.encode("utf-16"))]
    elif sys.platform == "darwin":
        commands = [(["pbcopy"], text.encode("utf-8"))]
    else:
        data = text.encode("utf-8")
        commands = [(["wl-copy"], data),
                    (["xclip", "-selection", "clipboard"], data),
                    (["xsel", "--clipboard", "--input"], data)]
    for command, data in commands:
        try:
            result = subprocess.run(
                command, input=data, capture_output=True, timeout=5, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            return
    raise OSError("No clipboard is available; the details are selected, "
                  "so copy them with Ctrl+C or Cmd+C.")


class _StartupProblemApi:
    """The four things the startup problem page can ask for, and nothing else."""

    def __init__(self, message: str, log_path: Optional[Path], *,
                 clipboard=None, folder_opener=None, url_opener=None,
                 close=None):
        import platform
        self.relaunch = False
        self._log_path = log_path
        self._details = "\n".join(filter(None, (
            f"{RELEASE_NAME} could not open.",
            message,
            f"Diagnostic log: {log_path}" if log_path is not None else "",
            f"System: {platform.platform()}",
        )))
        self._clipboard = clipboard or _set_clipboard_text
        self._folder_opener = folder_opener or _open_folder
        if url_opener is None:
            import webbrowser
            url_opener = webbrowser.open
        self._url_opener = url_opener
        self._close = close or _close_startup_window

    def copy_details(self) -> dict:
        try:
            self._clipboard(self._details)
            return {"ok": True, "message": "Copied. Paste it into a message on Discord."}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

    def open_log_folder(self) -> dict:
        if self._log_path is None:
            return {"ok": False, "error": "There is no log for this problem."}
        try:
            folder = Path(self._log_path).parent
            folder.mkdir(parents=True, exist_ok=True)
            self._folder_opener(folder)
            return {"ok": True, "message": f"Opened {folder}."}
        except OSError as exc:
            return {"ok": False, "error": f"Could not open the log folder: {exc}"}

    def open_support(self) -> dict:
        try:
            if not self._url_opener(FEEDBACK_URL):
                raise OSError("the browser did not open")
            return {"ok": True, "message": "Opened the CartoVox Discord in your browser."}
        except OSError as exc:
            return {"ok": False, "error": f"Could not open Discord ({exc}): {FEEDBACK_URL}"}

    def try_again(self) -> dict:
        self.relaunch = True
        self._close()
        return {"ok": True}


def _splash_html() -> str:
    """What the window shows while the local service starts behind it.

    The window used to appear only once the server worker answered, so a
    launch was a second or more of nothing (far longer on a first start
    after installing, while the system checks the new files). It opens at
    once now, on the same dark ground the app paints first.
    """
    import locale
    from world.ui_text import catalog
    words = catalog(locale.getlocale()[0] or "en")
    def message(key: str) -> str:
        return html.escape(words.get(key, key).replace("{name}", APP_TITLE))

    slow = message("Still opening {name}")
    retry = message("Try again")
    bridge_wait = message("The native bridge is not ready yet.")
    failed = message("CartoVox could not start.")
    release = html.escape(RELEASE_NAME)
    return f"""<!doctype html>
<html><head><meta charset='utf-8'><title>{APP_TITLE}</title><style>
body {{ background:#111317; color:#e9e4da; font:15px system-ui,sans-serif; margin:0;
       min-height:100vh; display:grid; place-items:center; cursor:progress; }}
main {{ display:grid; justify-items:center; gap:14px; }}
h1 {{ margin:0; font:600 34px Georgia,serif; color:#e9c46a; letter-spacing:.02em; }}
p {{ margin:0; color:#8d94a1; font-size:13px; min-height:1.5em; text-align:center; }}
.bar {{ width:180px; height:3px; border-radius:2px; background:#2a2e36; overflow:hidden; }}
.bar span {{ display:block; width:40%; height:100%; background:#e9c46a;
            animation:slide 1.2s ease-in-out infinite; }}
@keyframes slide {{ from {{ transform:translateX(-100%); }} to {{ transform:translateX(250%); }} }}
button {{ border:1px solid #e9c46a; border-radius:4px; padding:6px 13px; color:#e9e4da;
          background:#191c22; cursor:pointer; font:inherit; }}
button:focus-visible {{ outline:2px solid #e9c46a; outline-offset:3px; }}
#result:empty {{ display:none; }}
@media (prefers-reduced-motion: reduce) {{ .bar span {{ animation:none; width:100%; opacity:.5; }} }}
</style></head><body><main role='status' aria-live='polite'>
<h1>{APP_TITLE}</h1><div class='bar' role='progressbar' aria-label='Opening {APP_TITLE}'><span></span></div>
<p>{release}</p><p id='slow' hidden>{slow}</p>
<button id='retry' type='button' hidden>{retry}</button>
<p id='result' data-wait='{bridge_wait}' data-failed='{failed}'></p>
</main><script>
// Navigate only from this document. A restored splash can rejoin the same
// desktop session without restarting its worker or navigating a live editor.
var checking = false;
var leaving = false;
var statusLine = document.getElementById('result');
var retry = document.getElementById('retry');
function enter(url) {{
  if (url && !leaving) {{
    leaving = true;
    window.location.replace(url);
  }}
}}
window.cartovoxResumeSplash = function () {{
  var api = window.pywebview && window.pywebview.api;
  if (!api || !api.splash_destination) return false;
  if (checking || leaving) return true;
  checking = true;
  api.splash_destination().then(function (url) {{
    enter(url);
  }}).then(function () {{ checking = false; }}, function () {{ checking = false; }});
  return true;
}};
window.addEventListener('pageshow', function (event) {{
  if (event.persisted) {{ checking = false; leaving = false; }}
  window.cartovoxResumeSplash();
}});
window.addEventListener('pywebviewready', function () {{ window.cartovoxResumeSplash(); }});
setInterval(window.cartovoxResumeSplash, 5000);
retry.addEventListener('click', function () {{
  var api = window.pywebview && window.pywebview.api;
  if (!api || !api.start_app) {{ statusLine.textContent = statusLine.dataset.wait; return; }}
  retry.disabled = true;
  statusLine.textContent = '';
  api.start_app().then(function (result) {{
    if (result && result.ok) {{ leaving = false; enter(result.url); }}
    else statusLine.textContent = (result && result.error) || statusLine.dataset.failed;
  }}).catch(function () {{ statusLine.textContent = statusLine.dataset.failed; }})
    .then(function () {{ retry.disabled = false; }});
}});
setTimeout(function () {{ document.getElementById('slow').hidden = false; }}, 5000);
setTimeout(function () {{ retry.hidden = false; }}, 15000);
</script></body></html>"""


def _start_behind_splash(window, session: DesktopSession, api: "WindowApi",
                         trail: Optional[startup_watch.StartupTrail] = None) -> bool:
    """Start the local service while the splash shows, then open the app.

    Runs on its own thread. A failure turns the same window into the
    startup problem page, whose Try again starts the service again here
    instead of relaunching the whole program.
    """
    log = logging.getLogger(LOGGER_NAME)
    try:
        api._start_session()
        api._startup_problem = None
        if trail is not None:
            # The next page to load is the app (_note_page_loaded).
            trail.reach("service")
        # Replace the splash's history entry. A late startup callback must
        # leave an application page that already opened alone.
        evaluate = getattr(window, "evaluate_js", None)
        try:
            handled = evaluate and evaluate(
                "typeof window.cartovoxResumeSplash === 'function' ? "
                "window.cartovoxResumeSplash() : location.protocol === 'http:'")
        except Exception:
            handled = False
        if not handled:
            window.load_url(session.window_url)
        return True
    except BaseException as exc:
        log.exception("Startup behind the splash failed")
        if trail is not None:
            trail.note(f"local service did not start: {exc}")
        if isinstance(exc, AlreadyRunningError):
            message, log_path = str(exc), None
        else:
            message = f"The local application service failed to start: {exc}"
            log_path = session.log_path

        def try_again():
            window.load_html(_splash_html())
            threading.Thread(target=_start_behind_splash,
                             args=(window, session, api, trail),
                             name="cartovox-startup", daemon=True).start()

        api._startup_problem = _StartupProblemApi(message, log_path, close=try_again)
        try:
            window.load_html(_error_html(message, log_path))
        except Exception:
            log.exception("Could not show the startup problem in the window")
        return False


def _close_startup_window() -> None:
    import webview
    for window in list(getattr(webview, "windows", ())):
        window.destroy()


def _relaunch_command() -> list[str]:
    """This program again, as a window rather than as a server worker."""
    return worker_command()


#: The window browser's switch variables before this launch's safe graphics
#: added to them (main), so a relaunch decides safe graphics afresh.
_BROWSER_ENV_AT_START: dict = {}


def _relaunch() -> None:
    env = {key: value for key, value in os.environ.items() if key != WORKER_ENV}
    for key, value in _BROWSER_ENV_AT_START.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    kwargs: dict = {"env": env, "close_fds": True}
    if getattr(sys, "frozen", False):
        kwargs["cwd"] = None
    else:
        kwargs["cwd"] = str(Path(__file__).resolve().parents[1])
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(_relaunch_command(), **kwargs)


class WindowApi(DesktopApi):
    """The allowlisted native bridge, plus the startup problem page's buttons."""

    def __init__(self, session: DesktopSession):
        super().__init__(session)
        # Set while the window shows the startup problem page (_start_behind_splash).
        self._startup_problem: Optional[_StartupProblemApi] = None
        self._splash_ready = False
        self._start_lock = threading.Lock()
        # The launch's steps (desktop/startup_watch.py), when main keeps them.
        self._trail: Optional[startup_watch.StartupTrail] = None

    def _start_session(self) -> None:
        # A manual retry can arrive while the startup thread is still waiting.
        with self._start_lock:
            self._splash_ready = False
            self._session.start()
            self._splash_ready = True

    def splash_destination(self) -> Optional[str]:
        """Only an accepted, ready desktop session can hand off to its app."""
        if self._splash_ready and self._session.running and not self._licence_is_due():
            return self._session.window_url
        return None

    def startup_problem(self, action: str) -> dict:
        """The startup problem page's four buttons, while that page is shown."""
        problem = self._startup_problem
        if problem is None or action not in (
                "copy_details", "open_log_folder", "open_support", "try_again"):
            return {"ok": False, "error": "There is no startup problem to act on."}
        return getattr(problem, action)()

    def _licence_is_due(self) -> bool:
        """True while the licence page, not the dashboard, should be shown."""
        return licence_gate_required() and not licence_accepted(self._session.app_data_dir)

    def accept_licence(self) -> dict:
        """Record the agreement shown by this build."""
        if not self._licence_is_due():
            return {"ok": False, "error": "The licence has already been accepted."}
        try:
            record_acceptance(self._session.app_data_dir)
        except ValueError:
            return {"ok": False, "error": "The licence terms could not be read from this installation."}
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not record the licence acceptance")
            return {"ok": False, "error": "CartoVox could not save your acceptance on this computer."}
        return {"ok": True}

    def decline_licence(self) -> dict:
        """The licence page's Decline: close CartoVox without starting anything.

        The close takes the window's own road (_close_with_saved_tracing),
        which hands the work to a thread of its own and returns at once, so
        this bridge call never waits on the UI thread (WebView2 deadlocks a
        bridge call that does; see desktop/app_menu.py).
        """
        if not self._licence_is_due():
            return {"ok": False, "error": "The licence has already been accepted."}
        # The author reached the new app and chose to close it. Record the
        # healthy launch even if the page's loaded event has not run yet.
        self._record_update_launch()
        logging.getLogger(LOGGER_NAME).info("Licence declined; closing")
        return self.quit_app()

    def start_app(self) -> dict:
        """The licence page's Open CartoVox: start the local service."""
        if self._licence_is_due():
            return {"ok": False, "error": "Accept the licence terms before opening CartoVox."}
        try:
            self._start_session()
            if self._trail is not None:
                # The licence page goes to the app next (_note_page_loaded).
                self._trail.reach("service")
            return {"ok": True, "url": self._session.window_url}
        except AlreadyRunningError as exc:
            return {"ok": False, "error": str(exc)}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Startup after the licence page failed")
            return {"ok": False, "error": f"CartoVox could not start: {exc}"}


def _system_text() -> str:
    import platform
    return f"{platform.platform()} ({platform.machine() or 'unknown'})"


def _show_error(message: str, log_path: Optional[Path] = None) -> int:
    """Prefer a native error window, with a terminal fallback for developers."""
    print(f"{APP_TITLE}: {message}", file=sys.stderr)
    if log_path is not None:
        print(f"Diagnostic log: {log_path}", file=sys.stderr)
    try:
        import webview
    except ImportError:
        return 2

    api = _StartupProblemApi(message, log_path)
    webview.create_window(
        f"{APP_TITLE} — Startup problem",
        html=_error_html(message, log_path),
        js_api=api,
        width=680,
        height=440,
        min_size=(520, 360),
        background_color="#111317",
        text_select=True,
    )
    webview.start(private_mode=True, **_webview_start_options())
    return RELAUNCH_EXIT_CODE if api.relaunch else 1


# How long a close waits for author documents and drawing exports. An unconfirmed
# save asks first: Cancel keeps the window open so the author can recover their
# work and retry, OK closes without those edits (a hung page must not need a
# force quit).
CLOSE_SAVE_WAIT_SECONDS = 10.0
_AUTHOR_DOCUMENT_FLUSH = (
    "(async () => (await Promise.all(["
    "typeof tracingDraftsDomain === 'undefined' ? true : tracingDraftsDomain.flush(),"
    "typeof worldCanvasDomain === 'undefined' ? true : worldCanvasDomain.flushBeforeClose(),"
    "typeof manuscriptDomain === 'undefined' ? true : manuscriptDomain.flush(),"
    "typeof codexBulkDescribeDomain === 'undefined' ? true : codexBulkDescribeDomain.flush(),"
    "typeof worldBriefDomain === 'undefined' ? true : worldBriefDomain.save(),"
    "typeof renderStudioDomain === 'undefined' ? true : renderStudioDomain.flush(),"
    "typeof CartoVoxTabletopSession === 'undefined' ? true : CartoVoxTabletopSession.flush(),"
    "typeof embeddedPagesDomain === 'undefined' ? true : embeddedPagesDomain.flush()"
    "])).every(Boolean))()"
)


def _close_with_saved_tracing(window, session: DesktopSession, *, updater=None,
                              relaunch: bool = False) -> bool:
    """The window's closing handler: hold the close, then decide off the UI thread.

    Nothing here may block or open a dialog. Cocoa waits for this handler on
    its UI thread, and a pywebview dialog is drawn by that same thread, so a
    dialog opened from here (or from an evaluate_js callback, which Cocoa
    also runs on the UI thread) waits for itself forever. A tester closed
    the window during a world build and had to force quit: the "world work
    in progress" question was exactly that dialog.
    """
    if getattr(window, '_atlas_close_ready', False):
        window._atlas_close_ready = False
        return True
    if getattr(window, '_atlas_close_pending', False):
        return False
    if updater is not None and not updater.request_restart():
        return False
    window._atlas_close_pending = True
    kwargs = {"updater": updater} if updater is not None else {"relaunch": relaunch}
    threading.Thread(target=_close_when_confirmed, args=(window, session),
                     kwargs=kwargs, name='cartovox-close', daemon=True).start()
    return False


def _close_when_confirmed(window, session: DesktopSession, *, updater=None,
                          relaunch: bool = False) -> None:
    """Ask about running builds first, then save author documents, then close.

    ``relaunch`` (Settings' Restart now) marks the window so main hands back
    the relaunch code, only once the close has gone ahead: a close the
    author cancelled leaves nothing behind for the next one."""
    log = logging.getLogger(LOGGER_NAME)
    try:
        table_window = getattr(window, '_cartovox_tabletop', False)
        if updater is None and not table_window and not _confirm_close_if_busy(window, session):
            return
        loaded = getattr(getattr(window, 'events', None), 'loaded', None)
        if _page_is_dead(window):
            # Its render process stopped (Linux): nothing in it can be asked
            # or saved any more, and what the server holds is saved already.
            log.warning('Closing while the window page is not running; not asking it to save')
            saved = True
        else:
            saved = loaded is None or not loaded.is_set() or _author_documents_saved(window)
        if not table_window:
            saved = _open_tables_saved(window) and saved
        if updater is not None:
            if not saved:
                updater.stay_open()
                return
            plan = updater.install_plan()
            if plan is None:
                return
            window._cartovox_update_plan = plan
        elif not saved and not _confirm_close(
                window, 'Authoring changes have not been saved',
                'CartoVox could not confirm that all drawing, writing, tracing, map or tabletop '
                'edits were saved. Cancel to stay open: save or cancel any open naming form, wait '
                'for a drawing export to finish, resolve any save errors shown in the app, and '
                'try closing again. OK closes CartoVox without these edits.'):
            return
        if relaunch:
            window._cartovox_relaunch = True
        window._atlas_close_ready = True
        window.destroy()
    except Exception:
        window._atlas_close_ready = False
        log.exception('Could not close the window cleanly')
        if updater is not None:
            window._cartovox_update_plan = None
            updater.stay_open()
            return
        try:
            if _confirm_close(
                    window, 'CartoVox could not check before closing',
                    'CartoVox could not confirm that your work was saved. Cancel to stay open, '
                    'save your work and try closing again. OK closes CartoVox anyway.'):
                window._atlas_close_ready = True
                window.destroy()
        except Exception:
            log.exception('Close fallback failed')
    finally:
        window._atlas_close_pending = False


# MessageBoxW: OK and Cancel, a warning, above every other window, and
# brought forward.
_MB_CLOSE_QUESTION = 0x00000001 | 0x00000030 | 0x00040000 | 0x00010000
_IDOK = 1


def _confirm_close(window, title: str, message: str) -> bool:
    """A close question the author can see; OK is True.

    The close questions are asked from the close thread, never the closing
    handler. On Windows pywebview shows them with a WinForms message box
    that has no owner, and one raised from a thread that does not own the
    foreground opens behind CartoVox's window: an author pressing close saw
    nothing happen, every later press was ignored as a close already under
    way, and the app had to be ended from Task Manager. Windows gets a
    topmost box that brings itself forward instead.
    """
    if sys.platform == 'win32':
        try:
            import ctypes
            user32 = ctypes.WinDLL('user32', use_last_error=True)
            user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                           ctypes.c_wchar_p, ctypes.c_uint]
            user32.MessageBoxW.restype = ctypes.c_int
            return user32.MessageBoxW(None, message, title, _MB_CLOSE_QUESTION) == _IDOK
        except (OSError, AttributeError):
            logging.getLogger(LOGGER_NAME).warning(
                'Could not raise the close question on top; asking through the window', exc_info=True)
    return bool(window.create_confirmation_dialog(title, message))


_running_mutex = None


def _hold_running_mutex() -> None:
    """Windows: hold a named mutex for the life of the process, so the
    installer can tell CartoVox is open whatever its window title says (it
    looked for a window titled exactly "CartoVox", which a versioned title
    never matched). Elsewhere, and if Windows refuses, nothing happens."""
    global _running_mutex
    if sys.platform != "win32" or _running_mutex is not None:
        return
    try:
        import ctypes
        kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        _running_mutex = kernel.CreateMutexW(None, 0, RUNNING_MUTEX) or None
    except (OSError, AttributeError):
        logging.getLogger(LOGGER_NAME).warning("Could not hold the running-app mutex", exc_info=True)


def _page_is_dead(window) -> bool:
    """True while the window's page process has stopped and not come back."""
    watch = getattr(window, '_cartovox_render_watch', None)
    return bool(getattr(watch, 'dead', False))


def _author_documents_saved(window, timeout: Optional[float] = None) -> bool:
    """Ask the page to save pending author documents; False if it cannot say.

    The question goes from a thread of its own, so the close waits at most
    ``timeout`` however the window toolkit answers: pywebview's Qt backend
    holds the caller of ``evaluate_js`` until the page replies, and a page
    whose render process died never does. That held the close thread
    forever, and every later press of the close button was ignored as a
    close already under way.
    """
    timeout = CLOSE_SAVE_WAIT_SECONDS if timeout is None else timeout
    done = threading.Event()
    outcome = {'saved': False}

    def finished(saved):
        # Runs on the UI thread on Cocoa: record the answer and return at once.
        outcome['saved'] = saved is True
        done.set()

    def ask():
        try:
            window.evaluate_js(_AUTHOR_DOCUMENT_FLUSH, callback=finished)
        except Exception:
            logging.getLogger(LOGGER_NAME).exception('Could not flush author documents before close')
            done.set()

    threading.Thread(target=ask, name='cartovox-close-save', daemon=True).start()
    if not done.wait(timeout):
        logging.getLogger(LOGGER_NAME).warning(
            'Author documents did not confirm their save within %.0f s of close', timeout)
        return False
    return outcome['saved']


def _open_tables_saved(main_window) -> bool:
    """Before quitting the app, flush complete forms in its separate GM desks."""
    try:
        import webview
    except ImportError:
        return True
    saved = True
    for window in list(getattr(webview, 'windows', ())):
        if window is main_window or not getattr(window, '_cartovox_tabletop', False) \
                or getattr(window, '_cartovox_player', False):
            continue
        loaded = getattr(getattr(window, 'events', None), 'loaded', None)
        if loaded is not None and loaded.is_set():
            saved = _author_documents_saved(window) and saved
    return saved


def _close_tabletop_displays() -> None:
    """Application quit also closes its table windows, after their save check."""
    try:
        import webview
    except ImportError:
        return
    for window in list(getattr(webview, 'windows', ())):
        if getattr(window, '_cartovox_tabletop', False):
            window._atlas_close_ready = True
            window.destroy()


#: How long a second launch waits for the open window to take its request.
HANDOFF_WAIT_SECONDS = 3.0
_OPENED_EVENT = "window.dispatchEvent(new Event('cartovox:desktop-open'))"


class DesktopShell:
    """The window's native side: the menu bar, opened project files, and
    second launches that bring this window forward instead of failing.

    Every method that touches the window runs off the UI thread (menu
    items arrive on their own thread, see desktop/app_menu.py).
    """

    def __init__(self, window, session: DesktopSession, api: DesktopApi, *,
                 menu_bar=None, platform: Optional[str] = None, zoom: float = 1.0,
                 zoom_noted: Optional[Callable[[float], object]] = None):
        self.window = window
        self.session = session
        self.api = api
        self.platform = platform or sys.platform
        # The zoom the window was left at (window.json), and who keeps it.
        self.zoom = app_menu.saved_zoom(zoom)
        self._zoom_noted = zoom_noted
        self.minimized = False
        self._following_zoom = False
        self.handoff = Handoff(session.app_data_dir)
        # Tokens an earlier run handed out are never imported now.
        api._opened_files.clear()
        if menu_bar is None and app_menu.supported(self.platform):
            menu_bar = app_menu.MacMenuBar(self.dispatch, updates=api._updates is not None)
        self.menu_bar = menu_bar
        api._shell_update = self.update_menu
        api._zoom = self.zoom_page

    def start(self) -> None:
        """Once the window exists: build the bar and answer second launches."""
        events = getattr(self.window, "events", None)
        if events is not None:
            events.minimized += self._note_minimized
            events.restored += self._note_restored
        if self.menu_bar is not None:
            self.menu_bar.update({}, [])
        if self.zoom != 1.0:
            app_menu.set_page_zoom(self.window, self.zoom, self.platform)
        self._follow_native_zoom()
        self.handoff.watch(self.answer)

    def _follow_native_zoom(self) -> None:
        # This runs as the GUI loop starts, often before the window exists;
        # the loaded page's zoom restore tries again.
        if not self._following_zoom:
            self._following_zoom = app_menu.watch_native_zoom(
                self.window, self._note_zoom, self.platform)

    def stop(self) -> None:
        self.handoff.stop()

    def _note_minimized(self, *_args) -> None:
        self.minimized = True

    def _note_restored(self, *_args) -> None:
        self.minimized = False

    def _note_zoom(self, zoom: float) -> None:
        self.zoom = app_menu.saved_zoom(zoom)
        if self._zoom_noted is not None:
            self._zoom_noted(self.zoom)

    def zoom_page(self, action: str) -> Optional[float]:
        """Zoom In, Zoom Out or Actual Size (``shell:zoom-*``), from the menu
        bar, the palette or Ctrl/Cmd +/-/0; ``restore`` puts the remembered
        zoom back on a freshly loaded page. The zoom it is now, or None."""
        if action == "restore":
            self._follow_native_zoom()
            zoom = self.zoom
        elif action in app_menu.ZOOM_ACTIONS:
            zoom = app_menu.next_zoom(self.zoom, app_menu.ZOOM_ACTIONS[action])
        else:
            return None
        if not app_menu.set_page_zoom(self.window, zoom, self.platform):
            return None
        self._note_zoom(zoom)
        return self.zoom

    def update_menu(self, change: dict) -> None:
        if self.menu_bar is not None:
            self.menu_bar.update(change.get("labels"), change.get("recent"))

    def open_paths(self, paths, *, notify: bool = True) -> int:
        """Keep each project file for the page, then tell the page (which
        also asks for them when it starts)."""
        added = [entry for entry in (self.api._opened_files.add(path)
                                     for path in project_paths(paths)) if entry]
        if added and notify:
            logging.getLogger(LOGGER_NAME).info("Opening %d project file(s)", len(added))
            self.page(_OPENED_EVENT)
        return len(added)

    def answer(self, request: dict) -> None:
        """A second launch: come forward, and open what it was given."""
        self.bring_forward()
        self.open_paths(request.get("paths") or ())

    def bring_forward(self) -> None:
        try:
            if self.minimized:
                self.window.restore()
            self.window.show()
            if self.platform == "darwin":
                from PyObjCTools import AppHelper
                import AppKit
                AppHelper.callAfter(lambda: AppKit.NSApplication.sharedApplication()
                                    .activateIgnoringOtherApps_(True))
            elif self.platform == "win32":
                app_menu.raise_window(self.window)
            else:
                # Qt raises a window above others while it is topmost.
                self.window.on_top = True
                self.window.on_top = False
        except Exception:
            logging.getLogger(LOGGER_NAME).exception("Could not bring the window forward")

    def page(self, script: str) -> None:
        try:
            run = getattr(self.window, "run_js", None) or self.window.evaluate_js
            run(script)
        except Exception:
            logging.getLogger(LOGGER_NAME).exception("The page did not take a shell call")

    def dispatch(self, action: str) -> None:
        """One menu choice (desktop/app_menu.py MENU)."""
        if action.startswith("page:"):
            self.page(f"globalThis.CartoVoxDesktopShell?.run({json.dumps(action[5:])})")
        elif action in app_menu.ZOOM_ACTIONS:
            self.zoom_page(action)
        elif action == "shell:about":
            app_menu.show_about_panel(APP_TITLE, RELEASE_NUMBER, APP_VERSION)
        elif action == "shell:open-project":
            self.choose_project()
        elif action == "shell:worlds-folder":
            self.api.open_folder("worlds")
        elif action == "shell:logs-folder":
            self.api.open_folder("logs")
        elif action == "shell:discord":
            self.api.open_feedback_page()
        elif action == "shell:diagnostics":
            self.api.create_diagnostics_bundle()

    def choose_project(self) -> None:
        import webview
        chosen = self.window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=True,
            file_types=("CartoVox project (*.cartovox)",))
        if chosen:
            self.open_paths(chosen if isinstance(chosen, (list, tuple)) else [chosen])


def _after_window_opens(shell: DesktopShell, api, start_service: bool,
                        trail: Optional[startup_watch.StartupTrail] = None) -> None:
    """The GUI loop is running: build the menu bar, then (unless the licence
    page is up) start the local service behind the splash."""
    if trail is not None:
        trail.reach("gui")
    try:
        shell.start()
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("The desktop shell did not start")
    if start_service:
        _start_behind_splash(shell.window, shell.session, api, trail)


def _note_page_loaded(window, trail: Optional[startup_watch.StartupTrail],
                      watching: dict) -> None:
    """Each page the window loads: the first one starts the WebView2 process
    watch (Windows) or the render-process watch (Linux), each one tells
    that watch the page answers again, and the one after the service
    answered is the app, opened.

    Runs on a pywebview event thread. On Windows the window's address is a
    plain attribute (None for the splash and other pages given as HTML);
    elsewhere asking may wait for the UI thread, so the step decides.
    """
    log = logging.getLogger(LOGGER_NAME)
    render_watch = getattr(window, "_cartovox_render_watch", None)
    if not watching.get("started"):
        watching["started"] = True
        startup_watch.watch_webview2_processes(window, log, trail=trail)
        if render_watch is not None:
            render_watch.attach(window)
    if render_watch is not None:
        render_watch.page_loaded()
    if trail is None or trail.last_step != "service":
        return
    if sys.platform == "win32":
        try:
            address = str(window.get_current_url() or "")
        except Exception:  # noqa: BLE001 - then the step alone decides
            address = "http://"
        if not address.startswith("http://"):
            return
    trail.opened()
    log.info("The app page has loaded")


def _hand_over(session: DesktopSession, paths, *, wait: float = HANDOFF_WAIT_SECONDS) -> bool:
    """A second launch: ask the open window to come forward (and open
    ``paths``), then quit. False when nothing took the request in time."""
    if os.name == "nt":
        # The launch the author just started may give its turn at the front
        # to the window that is already open; otherwise it only flashes.
        pid = session.owner_pid()
        if pid:
            try:
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(int(pid))  # type: ignore[attr-defined]
            except (AttributeError, OSError, ValueError):
                pass
    try:
        request = Handoff(session.app_data_dir).send(paths)
    except OSError:
        return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not request.exists():
            return True
        time.sleep(0.05)
    windows_safe.discard(request)
    return False


def _describe_running_work(jobs: list) -> str:
    """'The world is being built (62% · Drawing the atlas)' or a plainer line."""
    job = jobs[0] if jobs and isinstance(jobs[0], dict) else {}
    detail = []
    progress = job.get('progress')  # percent, 0-100
    if isinstance(progress, (int, float)) and not isinstance(progress, bool):
        detail.append(f"{max(0, min(100, round(progress)))}%")
    step = str(job.get('current_step') or '').strip()
    if step:
        detail.append(step[:80])
    kind = str(job.get('kind') or '').strip().lower()
    if kind in ('', 'generation'):
        what = 'A world is being built'
    elif kind in ('resimulate', 'sculpt', 'rebuild_draft', 'version_update',
                  'resolution_upgrade', 'civilisation'):
        what = 'A world is being rebuilt'
    elif kind.startswith('atlas') or kind in ('player_atlas', 'render_studio', 'city_plans'):
        what = 'Maps are being drawn'
    else:
        what = 'World work is running'
    if len(jobs) > 1:
        what = f'{len(jobs)} world operations are running'
    return what + (f" ({' · '.join(detail)})" if detail else '')


def _confirm_close_if_busy(window, session: DesktopSession) -> bool:
    jobs = session.active_jobs()
    if jobs == []:
        return True
    if jobs is None:
        title = 'A world may still be building'
        message = (
            "CartoVox could not check whether a world is still being built; "
            "a build keeps it busy. If one is running, closing now stops it and "
            "leaves that world unfinished.\n\n"
            "Do you really want to close? Choose Cancel to keep CartoVox open, "
            "or OK to close anyway.")
    else:
        title = 'A world is being built'
        message = (
            f"{_describe_running_work(jobs)}. Please don't close CartoVox yet: "
            "closing now stops the build and leaves that world unfinished.\n\n"
            "Do you really want to close? Choose Cancel to keep CartoVox open "
            "and let it finish, or OK to close anyway.")
    try:
        return bool(_confirm_close(window, title, message))
    except BaseException:
        logging.getLogger(LOGGER_NAME).exception("Close confirmation failed")
        return True


def main() -> int:
    # The same executable plays two parts.  Marked as the worker, it only
    # serves: the local HTTP server and every generation, re-simulation, and
    # render run here, in a process with no window.  Otherwise it is the
    # window process, which spawns that worker and never runs a simulation,
    # so a long pure-Python stretch can no longer hold the window's
    # interpreter lock (a tester saw that as a frozen window and, on resize,
    # a crash).
    if is_worker_process():
        return run_server_worker()
    linux_qt_notes = _linux_qt_environment()
    session = DesktopSession()
    if sys.argv[1:2] == [APPLY_FLAG]:
        if sys.platform not in {"darwin", "linux"} or not getattr(sys, "frozen", False) or len(sys.argv) != 3:
            return 2
        configure_logging(session.app_data_dir / "logs", filename="updates.log")
        # Linux hands this flag only to a portable folder; the .deb's
        # helper is a shell script (desktop/linux_update.py).
        apply = apply_mac_update if sys.platform == "darwin" else apply_portable_update
        return apply(sys.argv[2], session.app_data_dir, ReleaseSource(PROOF_RELEASE_ORIGIN))
    smoke_seconds = _smoke_test_seconds()
    if smoke_seconds is not None:
        try:
            verify_frozen_crypto()
            session.start()
            logging.getLogger(LOGGER_NAME).info("Frozen runtime verified the Ed25519 test signature")
            logging.getLogger(LOGGER_NAME).info(
                "Frozen runtime smoke test will remain available for %.1f seconds",
                smoke_seconds,
            )
            time.sleep(smoke_seconds)
            return 0
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception(
                "Frozen runtime smoke test failed"
            )
            print(f"{APP_TITLE}: frozen runtime smoke test failed: {exc}", file=sys.stderr)
            return 2
        finally:
            session.stop()

    # One CartoVox per data folder. A second launch -- the app opened again,
    # or a project file double-clicked on Windows or Linux -- brings the open
    # window forward with its files and quits, instead of an error window.
    launch_files = project_paths(sys.argv[1:])
    try:
        session.claim()
    except AlreadyRunningError as exc:
        if _hand_over(session, launch_files):
            return 0
        return _show_error(str(exc))

    _hold_running_mutex()

    # This is the one window process for the data folder from here, so its
    # log starts now rather than when the local service starts: a launch that
    # froze or crashed before then used to leave nothing behind.
    log_dir = session.app_data_dir / "logs"
    log = logging.getLogger(LOGGER_NAME)
    trail = None
    safe_graphics, automatic_graphics = False, ""
    try:
        session.log_path = configure_logging(log_dir)
        startup_watch.enable_fault_log(log_dir)
        trail = startup_watch.StartupTrail(log_dir)
        log.info("%s (%s) starting on %s, %s logical processors",
                 RELEASE_NAME, APP_VERSION, _system_text(), os.cpu_count() or "?")
        for note in linux_qt_notes:
            log.info("Linux Qt: %s", note)
        if os.environ.get(startup_watch.WEBVIEW2_ARGUMENTS_ENV):
            log.info("%s is set: '%s'", startup_watch.WEBVIEW2_ARGUMENTS_ENV,
                     os.environ[startup_watch.WEBVIEW2_ARGUMENTS_ENV])
        if trail.previous_failed():
            log.warning("%s", trail.describe_previous())
        _BROWSER_ENV_AT_START.update(startup_watch.browser_environment_before(os.environ))
        automatic_graphics = _linux_automatic_graphics(os.environ)
        safe_graphics = startup_watch.choose_graphics(trail, session.app_data_dir, log,
                                                      automatic=automatic_graphics)
        trail.begin(safe_graphics=safe_graphics)
        startup_watch.StartupWatchdog(trail, log).start()
    except Exception:  # noqa: BLE001 - diagnostics never stop a launch
        log.exception("Startup diagnostics could not start")

    atexit.register(session.stop)
    # The server worker starts now, beside the window toolkit's import and
    # the window, not after them (DesktopSession.prestart); the splash then
    # waits only for what is left of its start. Not while the licence page
    # is due: nothing is served until it has been accepted.
    if not (licence_gate_required() and not licence_accepted(session.app_data_dir)):
        session.prestart()
    try:
        try:
            import webview
        except ImportError:
            return _show_error(
                "The desktop window dependency is not installed. Run "
                "'python3 -m pip install -r desktop/requirements.txt' and try again.",
                session.log_path,
            )

        # pywebview logs to a console a windowed build does not have.
        startup_watch.route_logger("pywebview", LOGGER_NAME)
        # CartoVox handles downloads itself through explicit API responses,
        # saved through dialogs that keep each file's extension.
        webview.settings["ALLOW_DOWNLOADS"] = True
        install_save_dialogs(webview, session.app_data_dir)
        session.webview_storage_dir.mkdir(parents=True, exist_ok=True)
        desktop_api = WindowApi(session)
        desktop_api._safe_graphics = safe_graphics
        desktop_api._safe_automatic = automatic_graphics
        desktop_api._trail = trail
        # It opens as large and where it was last closed, within the screens
        # there are now (desktop/window_geometry.py). Linux is not asked: the
        # question would choose a GUI backend before Qt is chosen, and its
        # compositors place windows themselves.
        backend = None
        if sys.platform == "win32":
            # Asking webview.screens first would select the default renderer.
            backend = webview.initialize("edgechromium")
            if not _windows_renderer_ready(backend):
                if trail is not None:
                    trail.closed()
                return 1
        screens = []
        if not sys.platform.startswith("linux"):
            try:
                screens = list(backend.get_screens() if backend is not None else webview.screens)
            except Exception:
                screens = []
        saved_geometry = window_geometry.read(session.app_data_dir)
        geometry = window_geometry.window_options(
            saved_geometry, screens, default=(1440, 900), minimum=(960, 640))
        saved_zoom = app_menu.saved_zoom(saved_geometry.get("zoom"))
        window_options = {
            "js_api": desktop_api,
            **geometry,
            "min_size": (960, 640),
            "background_color": "#111317",
            "text_select": True,
        }
        # The window opens at once: on the licence page the first time (and
        # when the licence changes), or on a splash while the local service
        # starts behind it (_start_behind_splash).
        licence_due = desktop_api._licence_is_due()
        window_options["html"] = licence_html(eula_text()) if licence_due else _splash_html()
        window = webview.create_window(WINDOW_TITLE, **window_options)
        if licence_due:
            window.events.loaded += desktop_api._record_update_launch
        # Linux: a page whose render process died is reopened, and closing
        # stops asking it anything meanwhile (startup_watch.RenderCrashWatch).
        render_watch = startup_watch.RenderCrashWatch(log, trail=trail, safe_graphics=safe_graphics)
        window._cartovox_render_watch = render_watch
        desktop_api._render_watch = render_watch
        if trail is not None:
            trail.reach("window")
        watching: dict = {}
        window.events.loaded += lambda: _note_page_loaded(window, trail, watching)
        geometry_tracker = window_geometry.GeometryTracker(
            session.app_data_dir, geometry, zoom=saved_zoom)
        geometry_tracker.attach(window)
        # pywebview event arguments vary by backend; capture our one window
        # explicitly instead of depending on optional callback injection.
        window.events.closing += lambda: _close_with_saved_tracing(window, session)
        # The title screen's Quit takes the same road as the close button.
        desktop_api._close_window = lambda: _close_with_saved_tracing(window, session)
        # Settings' Restart now (safe graphics): the same road, then main relaunches.
        desktop_api._restart_window = lambda: _close_with_saved_tracing(
            window, session, relaunch=True)
        if desktop_api._updates is not None:
            desktop_api._request_update_close = lambda: _close_with_saved_tracing(
                window, session, updater=desktop_api._updates)
        def app_closed():
            if trail is not None:
                trail.closed()
            try:
                geometry_tracker.save()
                _close_tabletop_displays()
            finally:
                session.stop()
        window.events.closed += app_closed
        shell = DesktopShell(window, session, desktop_api, zoom=saved_zoom,
                             zoom_noted=geometry_tracker.zoomed)
        window.events.closed += shell.stop
        # Files Finder or the Dock hands the app; the launch's own on Windows/Linux.
        if sys.platform == "darwin":
            app_menu.accept_opened_files(shell.open_paths)
        shell.open_paths(launch_files, notify=False)
        logging.getLogger(LOGGER_NAME).info("Opening native application window")
        webview.start(
            _after_window_opens,
            (shell, desktop_api, not licence_due, trail),
            # An installed build never opens the web inspector: it would
            # show the interface's code to anyone who pressed a key.
            debug=_debug_enabled() and not getattr(sys, "frozen", False),
            private_mode=False,
            storage_path=str(session.webview_storage_dir),
            **_webview_start_options(),
        )
        plan = getattr(window, "_cartovox_update_plan", None)
        if plan is not None:
            session.stop()
            start_handoff(plan)
            return 0
        return RELAUNCH_EXIT_CODE if getattr(window, "_cartovox_relaunch", False) else 0
    except BaseException as exc:
        logging.getLogger(LOGGER_NAME).exception("Native window failed")
        return _show_error(
            f"The native application window failed: {exc}", session.log_path
        )
    finally:
        session.stop()
        atexit.unregister(session.stop)


def run() -> int:
    """``main``, then the relaunch Try again asked for, once ``main`` has let go."""
    code = main()
    if code == RELAUNCH_EXIT_CODE:
        _relaunch()
        return 0
    return code


if __name__ == "__main__":
    # A continent map builds its tiles in worker processes
    # (world/continent_generation.py), and the World map draws its tiles in
    # them (world/map_tile_pool.py); in the installed app each starts as
    # this executable, and this hands it to its work before anything else.
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(run())
