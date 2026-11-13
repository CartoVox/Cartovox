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

from desktop.api import DesktopApi, FEEDBACK_URL, _open_folder
from desktop.delta_access import (
    AccessCodeError,
    DeltaAccessManager,
    Gate,
    delta_gate_required,
)
from desktop.delta_access.service import (
    DeltaService,
    UsageUploader,
    machine_facts,
    service_url,
)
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
from desktop.legal import UNAVAILABLE as EULA_UNAVAILABLE, read_document
from desktop.version import (
    APP_VERSION,
    EULA_EFFECTIVE_DATE,
    EULA_VERSION,
    RELEASE_NAME,
)
from world import windows_safe


APP_TITLE = "CartoVox"
# The release name carries the product's own ("CartoVox 1.0"); the About
# panel puts the name beside it, so it takes the number alone.
WINDOW_TITLE = RELEASE_NAME
RELEASE_NUMBER = RELEASE_NAME.removeprefix(APP_TITLE).strip() or RELEASE_NAME
#: What ``main`` returns when the author pressed Try again on the startup
#: problem page. The process relaunches itself only after ``main`` has
#: stopped its session and released the single-instance lock.
RELAUNCH_EXIT_CODE = 75


def _eula_text() -> str:
    """Return the bundled agreement as plain text, or the refusal message.

    The text is read through `desktop.legal`, the same reader `GET /api/legal`
    uses, so the activation gate and the settings surface cannot present
    different terms. `EULA_UNAVAILABLE` is a refusal rather than an empty box:
    a licence gate that silently showed no terms would record an acceptance
    nobody gave.
    """
    text = read_document("eula")
    if text is None:
        logging.getLogger(LOGGER_NAME).error(
            "The bundled licence terms could not be read")
        return EULA_UNAVAILABLE
    return text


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


def _linux_qt_environment(environ=None, platform: Optional[str] = None) -> None:
    """Run the window's Qt Quick scene on OpenGL on Linux.

    Qt WebEngine hands the window OpenGL textures. With Qt Quick on Vulkan
    -- some desktops export ``QSG_RHI_BACKEND=vulkan`` for every Qt app --
    the window stays black with "Backend texture is not a Vulkan texture"
    and "Compositor returned null texture" (an Arch tester on an AMD GPU).
    ``CARTOVOX_QSG_RHI_BACKEND`` still chooses another one for diagnosis.
    """
    environ = os.environ if environ is None else environ
    if not (platform or sys.platform).startswith("linux"):
        return
    environ["QSG_RHI_BACKEND"] = environ.get(LINUX_RHI_ENV) or "opengl"


def _webview_start_options() -> dict:
    """Select the backend bundled by each platform build.

    Linux packages include Qt WebEngine so they do not depend on a particular
    distribution's Python GTK bindings. macOS and Windows retain pywebview's
    native Cocoa/WebView2 selection.
    """
    return {"gui": "qt"} if sys.platform.startswith("linux") else {}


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
@media (prefers-reduced-motion: reduce) {{ .bar span {{ animation:none; width:100%; opacity:.5; }} }}
</style></head><body><main role='status' aria-live='polite'>
<h1>{APP_TITLE}</h1><div class='bar' role='progressbar' aria-label='Opening {APP_TITLE}'><span></span></div>
<p>{release}</p><p id='slow'></p>
</main><script>
setTimeout(function () {{
  document.getElementById('slow').textContent =
    'Still opening. The first start after installing or updating takes longer.';
}}, 5000);
</script></body></html>"""


def _start_behind_splash(window, session: DesktopSession, api: "DeltaDesktopApi",
                         telemetry: Optional["DeltaTelemetry"] = None,
                         trail: Optional[startup_watch.StartupTrail] = None) -> bool:
    """Start the local service while the splash shows, then open the app.

    Runs on its own thread. A failure turns the same window into the
    startup problem page, whose Try again starts the service again here
    instead of relaunching the whole program.
    """
    log = logging.getLogger(LOGGER_NAME)
    try:
        began = time.monotonic()
        session.start()
        if telemetry is not None:
            telemetry.startup(time.monotonic() - began, gated=False)
        api._startup_problem = None
        if trail is not None:
            # The next page to load is the app (_note_page_loaded).
            trail.reach("service")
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
                             args=(window, session, api, telemetry, trail),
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


def _relaunch() -> None:
    env = {key: value for key, value in os.environ.items() if key != WORKER_ENV}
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


MAX_CLIPBOARD_CHARS = 64 * 1024


def _windows_clipboard_text() -> str:
    """Read CF_UNICODETEXT straight from user32; no console window flashes."""
    import ctypes

    CF_UNICODETEXT = 13
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        raise OSError("The clipboard is in use by another application.")
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _clipboard_text() -> str:
    """Return the system clipboard as text using only what each OS ships.

    The activation page asks for this when the embedded browser refuses
    ``navigator.clipboard.readText`` (WebView2 does without a permission
    handler). Nothing is written back; nothing but text is read.
    """
    if os.name == "nt":
        try:
            return _windows_clipboard_text()
        except (OSError, AttributeError, ValueError):
            commands = [[
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw",
            ]]
    elif sys.platform == "darwin":
        commands = [["pbpaste"]]
    else:
        commands = [
            ["wl-paste", "--no-newline"],
            ["xclip", "-selection", "clipboard", "-o"],
            ["xsel", "--clipboard", "--output"],
        ]
    for command in commands:
        try:
            result = subprocess.run(
                command, capture_output=True, timeout=5, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            return result.stdout.decode("utf-8", errors="replace")
    raise OSError("No clipboard reader is available on this computer.")


GATE_COPY = {
    "unlock": ("Enter the Delta access code sent to you by the project owner, "
               "then read and accept the licence below."),
    "accept": ("Your access code is already filled in: read and accept the "
               "updated licence below, then press Unlock."),
    "connect": ("Delta builds report how they are used. This computer has not "
                "reached the Delta service recently: connect to the internet "
                "and press Unlock."),
    "revoked": ("This computer's access code has been withdrawn. Enter a new "
                "Delta access code from the project owner."),
}


def _activation_html(eula_text: str, gate: Optional[Gate] = None) -> str:
    """Return the self-contained gate a Delta build shows before it starts.

    The licence is presented here, before the local server starts, because this
    is the only screen an installed build shows before it can be used.  The
    acceptance is affirmative (a checkbox the tester must tick), recorded with
    the licence version, and re-checked on every launch, so publishing a new
    agreement re-prompts rather than grandfathering testers in silently.

    ``gate`` says why the screen is up. A tester re-prompted by a new licence,
    or asked to reconnect, finds their code already filled in.
    """
    gate = gate or Gate("unlock")
    terms_available = eula_text != EULA_UNAVAILABLE
    key_note = GATE_COPY.get(gate.state, GATE_COPY["unlock"])
    page = _ACTIVATION_TEMPLATE
    for token, value in (
        # Already plain text: `desktop.legal.read_document` strips the markdown
        # markers, so the gate and the settings surface show the same wording.
        ("__EULA_TEXT__", html.escape(eula_text)),
        ("__EULA_VERSION__", html.escape(EULA_VERSION)),
        ("__EULA_EFFECTIVE__", html.escape(EULA_EFFECTIVE_DATE)),
        ("__EULA_DISABLED__", "" if terms_available else " disabled"),
        ("__KEY_NOTE__", html.escape(key_note)),
        ("__STORED_KEY__", html.escape(gate.code)),
        ("__RELEASE__", html.escape(RELEASE_NAME)),
        ("__TERMS_AVAILABLE__", "true" if terms_available else "false"),
    ):
        page = page.replace(token, value)
    return page


# Kept as a literal rather than an f-string so every CSS and JavaScript brace
# stays a brace. The seven __TOKENS__ are substituted once, above.
_ACTIVATION_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CartoVox __RELEASE__</title><style>
:root { color-scheme:dark; --gold:#e9c46a; --ink:#111317; --panel:#191c22;
  --line:#343943; --copy:#e9e4da; --muted:#aeb5c1; --bad:#ef8f87; }
* { box-sizing:border-box; }
body { margin:0; min-height:100vh; display:grid; place-items:center; padding:28px;
  background:radial-gradient(circle at 50% 5%,#252b35 0,var(--ink) 55%);
  color:var(--copy); font:16px/1.5 system-ui,-apple-system,sans-serif; }
main { width:min(720px,100%); padding:42px; border:1px solid var(--line);
  border-radius:20px; background:rgba(25,28,34,.97); box-shadow:0 24px 80px #0008; }
.eyebrow { color:var(--gold); font-size:12px; font-weight:750; letter-spacing:.16em;
  text-transform:uppercase; }
h1 { margin:.35rem 0 .65rem; font:600 clamp(30px,5vw,44px) Georgia,serif; }
h2 { margin:0 0 .3rem; font:600 17px system-ui,sans-serif; }
p { color:var(--muted); }
label { display:block; margin:26px 0 8px; font-weight:700; color:var(--copy); }
input#key { width:100%; padding:14px 15px; letter-spacing:.08em; text-transform:uppercase;
  border:1px solid #464d59; border-radius:11px; background:#0e1014; color:var(--copy);
  font:18px/1.3 ui-monospace,SFMono-Regular,Consolas,monospace; }
input#key:focus { outline:2px solid #e9c46a77; border-color:var(--gold); }
.actions { display:flex; align-items:center; gap:16px; margin-top:16px; }
button { border:0; border-radius:10px; padding:12px 20px; color:#17140d;
  background:var(--gold); font:750 15px system-ui,sans-serif; cursor:pointer; }
button:disabled { opacity:.4; filter:grayscale(.6); cursor:not-allowed; }
#status { min-height:24px; color:var(--muted); }
#status.error { color:var(--bad); }
.privacy { margin-top:26px; padding-top:18px; border-top:1px solid var(--line);
  font-size:13px; }
.field-head { display:flex; align-items:baseline; justify-content:space-between; gap:12px; }
.field-head label { margin-bottom:8px; }
button.ghost { padding:6px 12px; color:var(--copy); background:transparent;
  border:1px solid #464d59; font-weight:600; font-size:13px; }
button.ghost:hover { border-color:var(--gold); color:var(--gold); }
.licence { margin-top:26px; padding-top:18px; border-top:1px solid var(--line); }
.licence-head { display:flex; align-items:baseline; justify-content:space-between;
  gap:12px; margin-bottom:10px; }
.licence-version { color:var(--muted); font-size:12px; white-space:nowrap; }
#eula { max-height:230px; overflow-y:auto; margin:0; padding:14px 16px;
  border:1px solid #464d59; border-radius:11px; background:#0e1014;
  color:#d8d3c9; font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;
  white-space:pre-wrap; overflow-wrap:break-word; }
#eula:focus { outline:2px solid #e9c46a77; border-color:var(--gold); }
.accept { display:flex; align-items:flex-start; gap:10px; margin:14px 0 4px;
  font-weight:600; color:var(--copy); cursor:pointer; }
.accept input { margin:4px 0 0; width:16px; height:16px; accent-color:var(--gold);
  flex:0 0 auto; }
#menu { position:fixed; z-index:10; min-width:172px; margin:0; padding:6px;
  list-style:none; border:1px solid #464d59; border-radius:10px;
  background:#1f232b; box-shadow:0 12px 40px #000a; }
#menu[hidden] { display:none; }
#menu button { display:flex; width:100%; justify-content:space-between; gap:18px;
  padding:8px 10px; border-radius:7px; color:var(--copy); background:transparent;
  font:500 14px system-ui,sans-serif; text-align:left; }
#menu button:hover, #menu button:focus-visible { background:#2b3039; color:var(--gold); outline:0; }
#menu button:disabled { opacity:.4; cursor:default; background:transparent; color:var(--copy); }
#menu kbd { font:12px ui-monospace,SFMono-Regular,Consolas,monospace; color:var(--muted); }
</style></head><body><main>
<div class="eyebrow">__RELEASE__ &middot; invited testers only</div>
<h1>Unlock CartoVox</h1>
<p>This build is limited to invited testers. __KEY_NOTE__</p>

<section class="licence" aria-labelledby="licence-title">
  <div class="licence-head">
    <h2 id="licence-title">End User License Agreement</h2>
    <span class="licence-version">Version __EULA_VERSION__ &middot;
      effective __EULA_EFFECTIVE__</span>
  </div>
  <pre id="eula" tabindex="0" aria-label="End User License Agreement, full text">__EULA_TEXT__</pre>
  <label class="accept" for="accept-eula">
    <input type="checkbox" id="accept-eula"__EULA_DISABLED__>
    <span>I have read and accept the End User License Agreement, including that
      I may not copy, share, resell, or redistribute CartoVox.</span>
  </label>
</section>

<form id="activation-form">
  <div class="field-head"><label for="key">Delta access code</label>
    <button id="paste" class="ghost" type="button"
      title="Paste the code from the clipboard">Paste</button></div>
  <input id="key" name="key" spellcheck="false" autocomplete="off" maxlength="40"
    placeholder="CVD-XXXX-XXXX-XXXX" value="__STORED_KEY__" required>
  <div class="actions"><button id="activate" type="submit" disabled>Unlock CartoVox</button>
    <span id="status" role="status" aria-live="polite"></span></div>
</form>
<p class="privacy">Unlocking registers this computer with the Delta service
once, over the internet. While you take part, CartoVox sends a usage report:
sessions, the tools and exports you use, errors, and how long work takes, tied
to your access code. It never sends your worlds, maps, lore or manuscripts.
Section 6 of the licence lists exactly what is sent.</p>
</main>
<ul id="menu" role="menu" aria-label="Code box" hidden>
  <li><button type="button" role="menuitem" data-command="paste">Paste <kbd>⌘/Ctrl+V</kbd></button></li>
  <li><button type="button" role="menuitem" data-command="cut">Cut <kbd>⌘/Ctrl+X</kbd></button></li>
  <li><button type="button" role="menuitem" data-command="copy">Copy <kbd>⌘/Ctrl+C</kbd></button></li>
  <li><button type="button" role="menuitem" data-command="select-all">Select all <kbd>⌘/Ctrl+A</kbd></button></li>
</ul>
<script>
const TERMS_AVAILABLE = __TERMS_AVAILABLE__;
const form = document.getElementById('activation-form');
const button = document.getElementById('activate');
const status = document.getElementById('status');
const accept = document.getElementById('accept-eula');
function show(message, error=false) {
  status.textContent = message; status.classList.toggle('error', error);
}
// Unlocking is only offered once the tester has affirmatively accepted the
// terms.  Keeping this in one function means a keyboard submit and a mouse
// click cannot disagree about whether acceptance happened.
function syncAcceptance() {
  button.disabled = !TERMS_AVAILABLE || !accept.checked;
}
accept.addEventListener('change', () => {
  syncAcceptance();
  if (accept.checked) show('');
});
syncAcceptance();
if (!TERMS_AVAILABLE) {
  show('The licence terms could not be read from this installation.', true);
}
// The embedded browser hides its own right-click menu, so testers who copy
// the key from an email had no Paste to reach for. This menu, and the Paste
// button, read the clipboard: the page's own clipboard API first, then the
// native bridge when the browser refuses (WebView2 does without a prompt).
const key = document.getElementById('key');
const menu = document.getElementById('menu');
async function readClipboard() {
  try {
    const text = await navigator.clipboard.readText();
    if (text) return text;
  } catch (_error) { /* Fall through to the native bridge. */ }
  const bridge = window.pywebview?.api?.read_clipboard;
  if (!bridge) return '';
  const result = await bridge();
  if (!result?.ok) throw new Error(result?.error || 'The clipboard could not be read.');
  return result.text || '';
}
async function pasteKey() {
  let text = '';
  try { text = await readClipboard(); }
  catch (error) { show(error?.message || 'The clipboard could not be read.', true); return; }
  if (!text) { show('The clipboard has no text to paste.', true); key.focus(); return; }
  const start = key.selectionStart ?? key.value.length;
  const end = key.selectionEnd ?? start;
  key.setRangeText(text, start, end, 'end');
  key.dispatchEvent(new Event('input', { bubbles: true }));
  key.focus();
  show('');
}
function hideMenu() { menu.hidden = true; }
function openMenu(x, y) {
  const hasSelection = key.selectionStart !== key.selectionEnd;
  menu.querySelector('[data-command="cut"]').disabled = !hasSelection;
  menu.querySelector('[data-command="copy"]').disabled = !hasSelection;
  menu.hidden = false;
  const rect = menu.getBoundingClientRect();
  menu.style.left = `${Math.max(8, Math.min(x, innerWidth - rect.width - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(y, innerHeight - rect.height - 8))}px`;
  menu.querySelector('[data-command="paste"]').focus();
}
function runCommand(command) {
  hideMenu();
  if (command === 'paste') { pasteKey(); return; }
  key.focus();
  if (command === 'select-all') { key.select(); return; }
  try { document.execCommand(command); } catch (_error) { /* Nothing to undo. */ }
}
key.addEventListener('contextmenu', event => {
  event.preventDefault();
  openMenu(event.clientX, event.clientY);
});
// Shift+F10 and the keyboard's menu key reach the same menu.
key.addEventListener('keydown', event => {
  if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
    event.preventDefault();
    const rect = key.getBoundingClientRect();
    openMenu(rect.left + 24, rect.top + 24);
  }
});
menu.addEventListener('click', event => {
  const item = event.target.closest('[data-command]');
  if (item && !item.disabled) runCommand(item.dataset.command);
});
menu.addEventListener('keydown', event => {
  if (event.key === 'Escape') { hideMenu(); key.focus(); }
});
document.addEventListener('pointerdown', event => {
  if (!menu.hidden && !menu.contains(event.target)) hideMenu();
});
window.addEventListener('blur', hideMenu);
window.addEventListener('resize', hideMenu);
document.getElementById('paste').addEventListener('click', pasteKey);
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!TERMS_AVAILABLE || !accept.checked) {
    show('Accept the licence terms before unlocking CartoVox.', true);
    return;
  }
  button.disabled = true; show('Checking the code…');
  try {
    if (!window.pywebview?.api) throw new Error('The native bridge is not ready yet.');
    const activation = await window.pywebview.api.activate_access(
      document.getElementById('key').value
    );
    if (!activation.ok) { show(activation.error || 'That code could not be used.', true); return; }
    show('Code accepted. Starting CartoVox…');
    const startup = await window.pywebview.api.start_app();
    if (!startup.ok) { show(startup.error || 'CartoVox could not start.', true); return; }
    window.location.replace(startup.url);
  } catch (error) {
    show(error?.message || 'CartoVox could not check that code.', true);
  } finally { syncAcceptance(); }
});
</script></body></html>"""


#: A running Delta app says it is still open this often, so a run that ends in
#: a crash, a forced quit or a power cut still counts its time.
HEARTBEAT_SECONDS = 300.0

#: Why an unlock failed, by the message the tester saw: never the code itself.
_UNLOCK_FAILURES = (
    ("typo", ("typing mistake",)), ("format", ("not a delta access code", "as text")),
    ("old_beta", ("beta keys",)), ("offline", ("internet", "reach the delta", "not answering")),
    ("limit", ("already unlocked",)), ("revoked", ("withdrawn",)), ("unknown", ("not recognised",)),
    ("licence", ("licence",)), ("storage", ("could not save",)), ("build", ("access-code list",)),
)


def _unlock_failure_kind(message: str) -> str:
    text = str(message or "").lower()
    for kind, phrases in _UNLOCK_FAILURES:
        if any(phrase in text for phrase in phrases):
            return kind
    return "other"


class DeltaTelemetry:
    """Usage reporting for one desktop run: queue, uploader, session events.

    It starts with the window process, gate or not, so the unlock screen is
    part of the session. Each open run keeps a small marker file in the queue
    folder, refreshed with every heartbeat and removed by a clean stop; a
    marker still there, and stale, at the next start is a run that ended
    without closing, and is reported as one.
    """

    def __init__(self, session: DesktopSession, access: DeltaAccessManager, *,
                 heartbeat: float = HEARTBEAT_SECONDS):
        import uuid
        self.session = session
        self.access = access
        self.queue_dir = session.app_data_dir / "usage"
        self.session_id = uuid.uuid4().hex
        self.started = time.monotonic()
        self.heartbeat = heartbeat
        self.uploader = UsageUploader(self.queue_dir, access.service,
                                      access.credentials, access.note_reply)
        self.running = False
        self.gate_since: Optional[float] = None
        self._halt = threading.Event()
        self._beat: Optional[threading.Thread] = None

    @property
    def marker(self) -> Path:
        return self.queue_dir / f"open-{self.session_id}.json"

    def seconds(self) -> float:
        return round(time.monotonic() - self.started, 1)

    def start(self) -> None:
        """Switch usage on for this process and the server worker it spawns."""
        if self.running:
            return
        from world import usage
        os.environ[usage.QUEUE_ENV] = str(self.queue_dir)
        os.environ[usage.SESSION_ENV] = self.session_id
        facts = machine_facts(APP_VERSION, RELEASE_NAME)
        usage.record("session", "start", slot=self.access.record().get("slot", ""), **facts)
        self._report_unclean_runs()
        self._touch_marker()
        self.uploader.start()
        self._halt.clear()
        self._beat = threading.Thread(target=self._heartbeat, name="delta-heartbeat", daemon=True)
        self._beat.start()
        self.running = True

    def stop(self) -> None:
        if not self.running:
            return
        from world import usage
        self._halt.set()
        # A beat already past its wait would otherwise land after the end and
        # put back the marker just removed, so the next run reports this clean
        # stop as a crash. The beat is a line in a file: waiting for it is cheap.
        if self._beat is not None and self._beat is not threading.current_thread():
            self._beat.join(timeout=5.0)
        self._beat = None
        usage.flush_counts()
        usage.record("session", "end", seconds=self.seconds())
        try:
            self.marker.unlink()
        except OSError:
            pass
        self.uploader.stop()
        self.running = False

    def _heartbeat(self) -> None:
        from world import usage
        while not self._halt.wait(self.heartbeat):
            usage.record("session", "alive", seconds=self.seconds())
            self._touch_marker()

    def _touch_marker(self) -> None:
        try:
            self.queue_dir.mkdir(parents=True, exist_ok=True)
            self.marker.write_text(json.dumps({"session": self.session_id,
                                               "seconds": self.seconds(),
                                               "version": APP_VERSION}), encoding="utf-8")
        except OSError:
            pass

    def _report_unclean_runs(self) -> None:
        """Earlier runs that never stopped: their marker outlived its heartbeat.

        A marker refreshed within two heartbeats may belong to a copy of the
        app that is still open (a second launch, refused as already running),
        so it is left alone until it is clearly stale.
        """
        from world import usage
        stale_after = self.heartbeat * 2 + 60
        for path in sorted(self.queue_dir.glob("open-*.json")):
            if path == self.marker:
                continue
            try:
                if time.time() - path.stat().st_mtime < stale_after:
                    continue
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            previous = previous if isinstance(previous, dict) else {}
            seconds = previous.get("seconds")
            usage.record("session", "unclean",
                         seconds=float(seconds) if isinstance(seconds, (int, float)) else None,
                         previous=str(previous.get("session") or "")[:40],
                         version=str(previous.get("version") or "")[:20])
            try:
                path.unlink()
            except OSError:
                pass

    def gate_shown(self, state: str) -> None:
        """The unlock screen came up, and why (unlock, accept, connect, revoked)."""
        from world import usage
        self.gate_since = time.monotonic()
        usage.record("session", "gate", state=str(state)[:20])

    def unlock_attempt(self, ok: bool, message: str = "", **facts) -> None:
        """One press of Unlock: whether it worked, why not, how long it took to get here."""
        from world import usage
        waited = round(time.monotonic() - self.gate_since, 1) if self.gate_since is not None else None
        usage.record("session", "unlock", ok=bool(ok),
                     reason="" if ok else _unlock_failure_kind(message),
                     seconds_on_gate=waited, **facts)

    def startup(self, seconds: float, *, gated: bool) -> None:
        """How long the local service took to come up behind the window."""
        from world import usage
        usage.record("perf", "app:startup", seconds=round(float(seconds), 2),
                     status="completed", after_unlock=bool(gated))


class DeltaDesktopApi(DesktopApi):
    """Expose activation plus the existing allowlisted native bridge."""

    def __init__(self, session: DesktopSession, access: DeltaAccessManager,
                 telemetry: Optional[DeltaTelemetry] = None):
        super().__init__(session)
        self._access = access
        self._telemetry = telemetry
        # Set while the window shows the startup problem page (_start_behind_splash).
        self._startup_problem: Optional[_StartupProblemApi] = None
        # The launch's steps (desktop/startup_watch.py), when main keeps them.
        self._trail: Optional[startup_watch.StartupTrail] = None

    def startup_problem(self, action: str) -> dict:
        """The startup problem page's four buttons, while that page is shown."""
        problem = self._startup_problem
        if problem is None or action not in (
                "copy_details", "open_log_folder", "open_support", "try_again"):
            return {"ok": False, "error": "There is no startup problem to act on."}
        return getattr(problem, action)()

    def _gate_is_up(self) -> bool:
        """True while the activation page, not the dashboard, should be shown."""
        return not self._access.gate(EULA_VERSION).open

    def activate_access(self, code: str, eula_version: str = "") -> dict:
        """Record a verified code against the licence version being shipped.

        The version is taken from this build rather than from the page, so a
        modified or replayed request cannot record acceptance of terms that
        were never displayed. A tester asked to reconnect presses the same
        button; the service is reached again either way.
        """
        # Whether a record was already on disk: a computer that unlocks twice
        # (and so counts twice against its code) should say why.
        before = self._access.record()
        facts = {"had_code": bool(before.get("code")), "had_install": bool(before.get("install_id"))}
        try:
            claims = self._access.activate(
                code, eula_version=EULA_VERSION,
                facts=machine_facts(APP_VERSION, RELEASE_NAME))
            gate = self._access.gate(EULA_VERSION)
            if not gate.open:
                self._note_unlock(False, gate.message, **facts)
                return {"ok": False, "error": gate.message}
            self._note_unlock(True, **facts)
            logging.getLogger(LOGGER_NAME).info(
                "Accepted Delta access code %s under EULA %s", claims["slot"], EULA_VERSION)
            return {"ok": True, "slot": claims["slot"], "eula_version": EULA_VERSION}
        except AccessCodeError as exc:
            self._note_unlock(False, str(exc), **facts)
            return {"ok": False, "error": str(exc)}
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not store Delta access")
            self._note_unlock(False, "could not save", **facts)
            return {
                "ok": False,
                "error": "The code is valid, but CartoVox could not save it on this computer.",
            }

    def _note_unlock(self, ok: bool, message: str = "", **facts) -> None:
        if self._telemetry is not None:
            try:
                self._telemetry.unlock_attempt(ok, message, **facts)
            except Exception:  # noqa: BLE001 - reporting never blocks an unlock
                logging.getLogger(LOGGER_NAME).debug("Unlock report skipped", exc_info=True)

    def read_clipboard(self) -> dict:
        """Clipboard text for the activation page's Paste, and only for it.

        Offered while the gate is up: once a code is stored and the current
        licence is accepted, the dashboard has no Paste of its own to serve, so
        the bridge stops answering.
        """
        if not self._gate_is_up():
            return {"ok": False, "error": "The clipboard is only read while unlocking."}
        try:
            text = _clipboard_text()
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        except BaseException:
            logging.getLogger(LOGGER_NAME).exception("Clipboard read failed")
            return {"ok": False, "error": "The clipboard could not be read."}
        return {"ok": True, "text": text[:MAX_CLIPBOARD_CHARS]}

    def start_app(self) -> dict:
        if self._gate_is_up():
            return {"ok": False,
                    "error": "A valid Delta access code and an accepted licence are required."}
        try:
            if self._telemetry is not None:
                self._telemetry.start()
            began = time.monotonic()
            self._session.start()
            if self._telemetry is not None:
                self._telemetry.startup(time.monotonic() - began, gated=True)
            if self._trail is not None:
                # The unlock page goes to the app next (_note_page_loaded).
                self._trail.reach("service")
            return {"ok": True, "url": self._session.window_url}
        except AlreadyRunningError as exc:
            return {"ok": False, "error": str(exc)}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Delta startup failed")
            return {"ok": False, "error": f"CartoVox could not start: {exc}"}

    def get_app_info(self) -> dict:
        info = super().get_app_info()
        info["release"] = RELEASE_NAME
        current = self._access.current()
        info["delta_access"] = {
            "active": current is not None,
            "slot": current.get("slot") if current else None,
            "usage_reporting": bool(self._telemetry and self._telemetry.running),
        }
        return info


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


def _close_with_saved_tracing(window, session: DesktopSession) -> bool:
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
    window._atlas_close_pending = True
    threading.Thread(target=_close_when_confirmed, args=(window, session),
                     name='cartovox-close', daemon=True).start()
    return False


def _close_when_confirmed(window, session: DesktopSession) -> None:
    """Ask about running builds first, then save author documents, then close."""
    log = logging.getLogger(LOGGER_NAME)
    try:
        table_window = getattr(window, '_cartovox_tabletop', False)
        if not table_window and not _confirm_close_if_busy(window, session):
            return
        loaded = getattr(getattr(window, 'events', None), 'loaded', None)
        saved = loaded is None or not loaded.is_set() or _author_documents_saved(window)
        if not table_window:
            saved = _open_tables_saved(window) and saved
        if not saved and not window.create_confirmation_dialog(
                'Authoring changes have not been saved',
                'CartoVox could not confirm that all drawing, writing, tracing, map or tabletop '
                'edits were saved. Cancel to stay open: save or cancel any open naming form, wait '
                'for a drawing export to finish, resolve any save errors shown in the app, and '
                'try closing again. OK closes CartoVox without these edits.'):
            return
        window._atlas_close_ready = True
        window.destroy()
    except Exception:
        window._atlas_close_ready = False
        log.exception('Could not close the window cleanly')
        try:
            if window.create_confirmation_dialog(
                    'CartoVox could not check before closing',
                    'CartoVox could not confirm that your work was saved. Cancel to stay open, '
                    'save your work and try closing again. OK closes CartoVox anyway.'):
                window._atlas_close_ready = True
                window.destroy()
        except Exception:
            log.exception('Close fallback failed')
    finally:
        window._atlas_close_pending = False


def _author_documents_saved(window, timeout: Optional[float] = None) -> bool:
    """Ask the page to save pending author documents; False if it cannot say."""
    timeout = CLOSE_SAVE_WAIT_SECONDS if timeout is None else timeout
    done = threading.Event()
    outcome = {'saved': False}

    def finished(saved):
        # Runs on the UI thread on Cocoa: record the answer and return at once.
        outcome['saved'] = saved is True
        done.set()

    try:
        window.evaluate_js(_AUTHOR_DOCUMENT_FLUSH, callback=finished)
    except Exception:
        logging.getLogger(LOGGER_NAME).exception('Could not flush author documents before close')
        return False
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
            menu_bar = app_menu.MacMenuBar(self.dispatch)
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


def _after_window_opens(shell: DesktopShell, api, telemetry, start_service: bool,
                        trail: Optional[startup_watch.StartupTrail] = None) -> None:
    """The GUI loop is running: build the menu bar, then (unless the unlock
    screen is up) start the local service behind the splash."""
    if trail is not None:
        trail.reach("gui")
    try:
        shell.start()
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("The desktop shell did not start")
    if start_service:
        _start_behind_splash(shell.window, shell.session, api, telemetry, trail)


def _note_page_loaded(window, trail: startup_watch.StartupTrail, watching: dict) -> None:
    """Each page the window loads: the first one starts the WebView2 process
    watch, and the one after the service answered is the app, opened.

    Runs on a pywebview event thread. On Windows the window's address is a
    plain attribute (None for the splash and other pages given as HTML);
    elsewhere asking may wait for the UI thread, so the step decides.
    """
    log = logging.getLogger(LOGGER_NAME)
    if not watching.get("started"):
        watching["started"] = True
        startup_watch.watch_webview2_processes(window, log, trail=trail)
    if trail.last_step != "service":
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
        return bool(window.create_confirmation_dialog(title, message))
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
    _linux_qt_environment()
    session = DesktopSession()
    smoke_seconds = _smoke_test_seconds()
    if smoke_seconds is not None:
        try:
            session.start()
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

    # This is the one window process for the data folder from here, so its
    # log starts now rather than when the local service starts: a launch that
    # froze or crashed before then used to leave nothing behind.
    log_dir = session.app_data_dir / "logs"
    log = logging.getLogger(LOGGER_NAME)
    trail = None
    try:
        session.log_path = configure_logging(log_dir)
        startup_watch.enable_fault_log(log_dir)
        trail = startup_watch.StartupTrail(log_dir)
        log.info("%s (%s) starting on %s, %s logical processors",
                 RELEASE_NAME, APP_VERSION, _system_text(), os.cpu_count() or "?")
        if os.environ.get(startup_watch.WEBVIEW2_ARGUMENTS_ENV):
            log.info("%s is set: '%s'", startup_watch.WEBVIEW2_ARGUMENTS_ENV,
                     os.environ[startup_watch.WEBVIEW2_ARGUMENTS_ENV])
        if trail.previous_failed():
            log.warning("%s", trail.describe_previous())
        safe_graphics = startup_watch.choose_graphics(trail, session.app_data_dir, log)
        trail.begin(safe_graphics=safe_graphics)
        startup_watch.StartupWatchdog(trail, log).start()
    except Exception:  # noqa: BLE001 - diagnostics never stop a launch
        log.exception("Startup diagnostics could not start")

    service = DeltaService(service_url(), user_agent=f"CartoVox/{APP_VERSION}")
    access = DeltaAccessManager(session.app_data_dir, service=service)
    gated = delta_gate_required()
    # The gate comes up for no usable code, a code accepted under an older
    # licence, a withdrawn code, or a computer that has not reached the Delta
    # service within the grace period (desktop/delta_access/access.py).
    gate = access.gate(EULA_VERSION) if gated else Gate("open")
    activation_required = not gate.open
    telemetry = DeltaTelemetry(session, access) if gated else None
    if telemetry is not None:
        # The session starts with the window, so time spent unlocking counts
        # and the unlock screen's own events have a session to belong to.
        telemetry.start()
        if activation_required:
            telemetry.gate_shown(gate.state)
    atexit.register(session.stop)
    if telemetry is not None:
        atexit.register(telemetry.stop)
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
        desktop_api = DeltaDesktopApi(session, access, telemetry)
        desktop_api._trail = trail
        # It opens as large and where it was last closed, within the screens
        # there are now (desktop/window_geometry.py). Linux is not asked: the
        # question would choose a GUI backend before Qt is chosen, and its
        # compositors place windows themselves.
        screens = []
        if not sys.platform.startswith("linux"):
            try:
                screens = list(webview.screens)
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
        # The window opens at once: on the unlock screen, or on a splash while
        # the local service starts behind it (_start_behind_splash).
        if activation_required:
            window_options["html"] = _activation_html(_eula_text(), gate)
        else:
            window_options["html"] = _splash_html()
        window = webview.create_window(WINDOW_TITLE, **window_options)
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
        # The page names the open world in the title bar (atlas-command.js).
        desktop_api._set_title = lambda text: window.set_title(
            f"{text} — {WINDOW_TITLE}" if text else WINDOW_TITLE)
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
            (shell, desktop_api, telemetry, not activation_required, trail),
            # An installed build never opens the web inspector: it would
            # show the interface's code to anyone who pressed a key.
            debug=_debug_enabled() and not getattr(sys, "frozen", False),
            private_mode=False,
            storage_path=str(session.webview_storage_dir),
            **_webview_start_options(),
        )
        return 0
    except BaseException as exc:
        logging.getLogger(LOGGER_NAME).exception("Native window failed")
        return _show_error(
            f"The native application window failed: {exc}", session.log_path
        )
    finally:
        session.stop()
        atexit.unregister(session.stop)
        if telemetry is not None:
            telemetry.stop()
            atexit.unregister(telemetry.stop)


def run() -> int:
    """``main``, then the relaunch Try again asked for, once ``main`` has let go."""
    code = main()
    if code == RELAUNCH_EXIT_CODE:
        _relaunch()
        return 0
    return code


if __name__ == "__main__":
    # A continent map builds its tiles in worker processes
    # (world/continent_generation.py); in the installed app each starts as
    # this executable, and this hands it to its tile before anything else.
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(run())
