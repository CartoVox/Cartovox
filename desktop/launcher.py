"""Native Atlas Studio entry point.

Development:
    python3 -m desktop.launcher

The eventual PyInstaller executables use ``main`` as their GUI entry point.
"""

from __future__ import annotations

import atexit
import html
import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

from desktop.api import DesktopApi
from desktop.beta_access import BetaLicenseManager, LicenseError, beta_gate_required
from desktop.lifecycle import (
    AlreadyRunningError,
    DesktopSession,
    LOGGER_NAME,
    is_worker_process,
    run_server_worker,
)


APP_TITLE = "Atlas Studio"


def _debug_enabled() -> bool:
    value = os.environ.get("ATLAS_STUDIO_DESKTOP_DEBUG", "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _smoke_test_seconds() -> float | None:
    """Return the bounded headless runtime-smoke duration requested by CI."""
    value = os.environ.get("ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError as exc:
        raise ValueError(
            "ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS must be a number"
        ) from exc
    if not 1.0 <= seconds <= 120.0:
        raise ValueError(
            "ATLAS_STUDIO_DESKTOP_SMOKE_SECONDS must be between 1 and 120"
        )
    return seconds


def _webview_start_options() -> dict:
    """Select the backend bundled by each platform build.

    Linux packages include Qt WebEngine so they do not depend on a particular
    distribution's Python GTK bindings. macOS and Windows retain pywebview's
    native Cocoa/WebView2 selection.
    """
    return {"gui": "qt"} if sys.platform.startswith("linux") else {}


def _error_html(message: str, log_path: Optional[Path]) -> str:
    safe_message = html.escape(message)
    log_note = ""
    if log_path is not None:
        log_note = (
            "<p class='path'>Diagnostic log:<br>"
            f"<code>{html.escape(str(log_path))}</code></p>"
        )
    return f"""<!doctype html>
<html><head><meta charset='utf-8'><style>
body {{ background:#111317; color:#e9e4da; font:16px system-ui,sans-serif;
       margin:0; min-height:100vh; display:grid; place-items:center; }}
main {{ max-width:540px; padding:42px; }}
h1 {{ font:600 28px Georgia,serif; color:#e9c46a; }}
p {{ line-height:1.55; color:#b7bdc9; }}
.path {{ font-size:13px; }} code {{ overflow-wrap:anywhere; color:#d7dae0; }}
</style></head><body><main><h1>Atlas Studio could not open</h1>
<p>{safe_message}</p>{log_note}</main></body></html>"""


def _activation_html() -> str:
    """Return the self-contained first-launch gate for controlled beta builds."""
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Atlas Studio beta access</title><style>
:root { color-scheme:dark; --gold:#e9c46a; --ink:#111317; --panel:#191c22;
  --line:#343943; --copy:#e9e4da; --muted:#aeb5c1; --bad:#ef8f87; }
* { box-sizing:border-box; }
body { margin:0; min-height:100vh; display:grid; place-items:center; padding:28px;
  background:radial-gradient(circle at 50% 5%,#252b35 0,var(--ink) 55%);
  color:var(--copy); font:16px/1.5 system-ui,-apple-system,sans-serif; }
main { width:min(680px,100%); padding:42px; border:1px solid var(--line);
  border-radius:20px; background:rgba(25,28,34,.97); box-shadow:0 24px 80px #0008; }
.eyebrow { color:var(--gold); font-size:12px; font-weight:750; letter-spacing:.16em;
  text-transform:uppercase; }
h1 { margin:.35rem 0 .65rem; font:600 clamp(30px,5vw,44px) Georgia,serif; }
p { color:var(--muted); }
label { display:block; margin:26px 0 8px; font-weight:700; color:var(--copy); }
textarea { width:100%; min-height:124px; resize:vertical; padding:14px 15px;
  border:1px solid #464d59; border-radius:11px; background:#0e1014; color:var(--copy);
  font:13px/1.45 ui-monospace,SFMono-Regular,Consolas,monospace; }
textarea:focus { outline:2px solid #e9c46a77; border-color:var(--gold); }
.actions { display:flex; align-items:center; gap:16px; margin-top:16px; }
button { border:0; border-radius:10px; padding:12px 20px; color:#17140d;
  background:var(--gold); font:750 15px system-ui,sans-serif; cursor:pointer; }
button:disabled { opacity:.55; cursor:wait; }
#status { min-height:24px; color:var(--muted); }
#status.error { color:var(--bad); }
.privacy { margin-top:26px; padding-top:18px; border-top:1px solid var(--line);
  font-size:13px; }
</style></head><body><main>
<div class="eyebrow">Private technical alpha</div>
<h1>Unlock Atlas Studio</h1>
<p>This build is limited to invited testers. Paste the unique beta key sent to
you by the project owner. Activation happens entirely on this computer.</p>
<form id="activation-form">
  <label for="key">Beta access key</label>
  <textarea id="key" name="key" spellcheck="false" autocomplete="off"
    placeholder="ATLAS-BETA-1.…" required></textarea>
  <div class="actions"><button id="activate" type="submit">Unlock Atlas</button>
    <span id="status" role="status" aria-live="polite"></span></div>
</form>
<p class="privacy">No account, telemetry, or internet connection is required.
The key is stored only in Atlas Studio's private application-data folder.</p>
</main><script>
const form = document.getElementById('activation-form');
const button = document.getElementById('activate');
const status = document.getElementById('status');
function show(message, error=false) {
  status.textContent = message; status.classList.toggle('error', error);
}
form.addEventListener('submit', async event => {
  event.preventDefault(); button.disabled = true; show('Checking key…');
  try {
    if (!window.pywebview?.api) throw new Error('The native bridge is not ready yet.');
    const activation = await window.pywebview.api.activate_beta(
      document.getElementById('key').value
    );
    if (!activation.ok) { show(activation.error || 'That key could not be used.', true); return; }
    show('Key accepted. Starting Atlas…');
    const startup = await window.pywebview.api.start_beta();
    if (!startup.ok) { show(startup.error || 'Atlas could not start.', true); return; }
    window.location.replace(startup.url);
  } catch (error) {
    show(error?.message || 'Atlas could not verify that key.', true);
  } finally { button.disabled = false; }
});
</script></body></html>"""


class BetaDesktopApi(DesktopApi):
    """Expose activation plus the existing allowlisted native bridge."""

    def __init__(self, session: DesktopSession, licenses: BetaLicenseManager):
        super().__init__(session)
        self._licenses = licenses

    def activate_beta(self, key: str) -> dict:
        try:
            claims = self._licenses.activate(key)
            logging.getLogger(LOGGER_NAME).info("Accepted a valid beta access key")
            return {
                "ok": True,
                "license_id": claims["id"],
                "cohort": claims["cohort"],
            }
        except LicenseError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError:
            logging.getLogger(LOGGER_NAME).exception("Could not store beta access")
            return {
                "ok": False,
                "error": "The key is valid, but Atlas could not save it on this computer.",
            }

    def start_beta(self) -> dict:
        if self._licenses.current_license() is None:
            return {"ok": False, "error": "A valid beta key is required."}
        try:
            self._session.start()
            return {"ok": True, "url": self._session.url}
        except AlreadyRunningError as exc:
            return {"ok": False, "error": str(exc)}
        except BaseException as exc:
            logging.getLogger(LOGGER_NAME).exception("Licensed beta startup failed")
            return {"ok": False, "error": f"Atlas could not start: {exc}"}

    def get_app_info(self) -> dict:
        info = super().get_app_info()
        license_claims = self._licenses.current_license()
        info["beta_access"] = {
            "active": license_claims is not None,
            "license_id": license_claims.get("id") if license_claims else None,
            "cohort": license_claims.get("cohort") if license_claims else None,
        }
        return info


def _show_error(message: str, log_path: Optional[Path] = None) -> int:
    """Prefer a native error window, with a terminal fallback for developers."""
    print(f"{APP_TITLE}: {message}", file=sys.stderr)
    if log_path is not None:
        print(f"Diagnostic log: {log_path}", file=sys.stderr)
    try:
        import webview
    except ImportError:
        return 2

    webview.create_window(
        f"{APP_TITLE} — Startup problem",
        html=_error_html(message, log_path),
        width=660,
        height=390,
        min_size=(520, 320),
        background_color="#111317",
        text_select=True,
    )
    webview.start(private_mode=True, **_webview_start_options())
    return 1


def _confirm_close_if_busy(window, session: DesktopSession) -> bool:
    jobs = session.active_jobs()
    if not jobs:
        return True
    count = len(jobs)
    noun = "operation is" if count == 1 else "operations are"
    message = (
        f"{count} world {noun} still running. Closing Atlas now will stop "
        "that work and may leave incomplete local files.\n\n"
        "Choose Cancel to return to Atlas and let it finish, or OK to close anyway."
    )
    try:
        return bool(window.create_confirmation_dialog("World work in progress", message))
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

    licenses = BetaLicenseManager(session.app_data_dir)
    activation_required = (
        beta_gate_required() and licenses.current_license() is None
    )
    if not activation_required:
        try:
            session.start()
        except AlreadyRunningError as exc:
            return _show_error(str(exc))
        except BaseException as exc:
            return _show_error(
                f"The local application service failed to start: {exc}",
                session.log_path,
            )

    atexit.register(session.stop)
    try:
        try:
            import webview
        except ImportError:
            return _show_error(
                "The desktop window dependency is not installed. Run "
                "'python3 -m pip install -r desktop/requirements.txt' and try again.",
                session.log_path,
            )

        # Atlas handles downloads itself through explicit API responses.
        webview.settings["ALLOW_DOWNLOADS"] = True
        session.webview_storage_dir.mkdir(parents=True, exist_ok=True)
        desktop_api = BetaDesktopApi(session, licenses)
        window_options = {
            "js_api": desktop_api,
            "width": 1440,
            "height": 900,
            "min_size": (960, 640),
            "background_color": "#111317",
            "text_select": True,
        }
        if activation_required:
            window_options["html"] = _activation_html()
        else:
            window_options["url"] = session.url
        window = webview.create_window(APP_TITLE, **window_options)
        desktop_api._window_closer = window.destroy
        # pywebview event arguments vary by backend; capture our one window
        # explicitly instead of depending on optional callback injection.
        window.events.closing += lambda: _confirm_close_if_busy(window, session)
        window.events.closed += session.stop
        logging.getLogger(LOGGER_NAME).info("Opening native application window")
        webview.start(
            debug=_debug_enabled(),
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


if __name__ == "__main__":
    raise SystemExit(main())
