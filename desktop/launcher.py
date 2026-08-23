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
from pathlib import Path
from typing import Optional

from desktop.api import DesktopApi
from desktop.lifecycle import (
    AlreadyRunningError,
    DesktopSession,
    LOGGER_NAME,
)


APP_TITLE = "Atlas Studio"


def _debug_enabled() -> bool:
    value = os.environ.get("ATLAS_STUDIO_DESKTOP_DEBUG", "").strip().lower()
    return value in {"1", "true", "yes", "on"}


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
    webview.start(private_mode=True)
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
    session = DesktopSession()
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
        desktop_api = DesktopApi(session)
        window = webview.create_window(
            APP_TITLE,
            url=session.url,
            js_api=desktop_api,
            width=1440,
            height=900,
            min_size=(960, 640),
            background_color="#111317",
            text_select=True,
        )
        # pywebview event arguments vary by backend; capture our one window
        # explicitly instead of depending on optional callback injection.
        window.events.closing += lambda: _confirm_close_if_busy(window, session)
        window.events.closed += session.stop
        logging.getLogger(LOGGER_NAME).info("Opening native application window")
        webview.start(
            debug=_debug_enabled(),
            private_mode=False,
            storage_path=str(session.webview_storage_dir),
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
