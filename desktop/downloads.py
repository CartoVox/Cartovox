"""The window's save dialogs: every download is saved with its extension.

A tester's downloads arrived with no extension. pywebview (6.2) draws the
save dialog itself on each platform, and each of its dialogs could lose it:

* Windows (WebView2): the only filter was "All files (*.*)" and there was no
  default extension, so a name the author typed was saved exactly as typed.
* macOS (WKWebView): the panel allowed every type, the same; and a download
  that arrived as a page (a plain link to a file) was fetched a second time
  outside the window's session, without the window's credential.
* Linux (Qt WebEngine): the name came from the download's address -- a
  blob's id, ``export``, a whole data URL -- rather than the name the page
  or the server gave, and the save then called ``setPath``, which Qt 6 does
  not have.

:func:`install` replaces those three handlers, once pywebview has chosen its
backend, with ones that start from the name the page or server gave (made
whole by world/download_names.py), offer that file type in the dialog, and
add its extension when the author types a name without one.

Where a download goes is the author's choice (Settings › Data & privacy ›
Where downloads go, kept in ``downloads.json`` in the app's state folder):
asked each time, in a dialog that opens in the last folder they saved to,
or saved straight into one folder they chose, never over a file already
there. Either way the page is told where the file went. On a Mac the panel
also opens expanded, with its folder browser and New Folder button: its
collapsed form showed only a "Where: Downloads" pop-up, and an author
who never saw the browser could not find where to choose a folder.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from desktop.lifecycle import LOGGER_NAME
from world import windows_safe
from world.download_names import download_name, name_extension

#: The author's choice of where downloads go, in the app's state folder.
PREFERENCES_FILENAME = "downloads.json"
#: Ask where to save each download, or save it in the chosen folder.
ASK, FOLDER = "ask", "folder"
#: The page event that says where a download was saved
#: (web/desktop-shell.js shows it).
SAVED_EVENT = "cartovox:download-saved"


@dataclass(frozen=True)
class SavePlan:
    """What a save dialog offers: the name, and the extension it must keep."""

    name: str
    extension: Optional[str]


def save_plan(suggested: str, content_type: str = "", url: str = "") -> SavePlan:
    """The name a download is offered under.

    ``suggested`` is the name the web view worked out (the page's
    ``download`` name, or the server's); when it has none, the last part of
    an ordinary address stands in. A blob or data address has no name in it.
    """
    name = os.path.basename(str(suggested or "").replace("\\", "/"))
    address = urllib.parse.urlsplit(str(url or ""))
    if not name and address.scheme in ("http", "https", "file"):
        name = urllib.parse.unquote(address.path.rsplit("/", 1)[-1])
    named = download_name(name, content_type)
    return SavePlan(named, name_extension(named))


def chosen_path(path: str, plan: SavePlan) -> str:
    """The path the author chose, with the plan's extension when the name
    they typed ends in none. A known extension they typed is kept."""
    folder, base = os.path.split(str(path))
    if not plan.extension or name_extension(base):
        return str(path)
    return os.path.join(folder, f"{base}.{plan.extension}")


def type_pattern(plan: SavePlan) -> str:
    """``PNG (*.png)``: a file type named by its extension, in every language."""
    return f"{plan.extension.upper()} (*.{plan.extension})" if plan.extension else ""


def windows_filter(plan: SavePlan, all_files: str = "All files") -> str:
    """A WinForms filter that lists the download's own type first."""
    every = f"{all_files} (*.*)|*.*"
    if not plan.extension:
        return every
    return f"{type_pattern(plan)}|*.{plan.extension}|{every}"


# ---- where downloads go ----------------------------------------------------

@dataclass(frozen=True)
class DownloadChoice:
    """``mode`` is ASK or FOLDER; ``folder`` the one FOLDER saves into;
    ``last_folder`` where the author last saved through a dialog."""

    mode: str = ASK
    folder: str = ""
    last_folder: str = ""

    def as_dict(self) -> dict:
        return {"mode": self.mode, "folder": self.folder, "last_folder": self.last_folder}


def read_choice(state_folder: Any) -> DownloadChoice:
    """The saved choice; asking, with no folder remembered, when there is none."""
    if not state_folder:
        return DownloadChoice()
    try:
        data = json.loads((Path(state_folder) / PREFERENCES_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DownloadChoice()
    if not isinstance(data, dict):
        return DownloadChoice()
    text = lambda key: data.get(key) if isinstance(data.get(key), str) else ""
    mode = FOLDER if data.get("mode") == FOLDER and text("folder") else ASK
    return DownloadChoice(mode, text("folder"), text("last_folder"))


def write_choice(state_folder: Any, choice: DownloadChoice) -> None:
    folder = Path(state_folder)
    folder.mkdir(parents=True, exist_ok=True)
    windows_safe.atomic_write_text(folder / PREFERENCES_FILENAME,
                                   json.dumps(choice.as_dict(), sort_keys=True))


def unique_path(folder: str, name: str, taken: Any = ()) -> str:
    """``folder/name``, or ``name (2)``, ``name (3)``… before its extension
    when a file of that name is there or already promised to a download."""
    known = name_extension(name)
    # "Map v1.5" has no extension: its number is kept whole.
    stem, extension = (name[:-len(known) - 1], name[-len(known) - 1:]) if known else (name, "")
    candidate = os.path.join(folder, name)
    count = 2
    while os.path.exists(candidate) or candidate in taken:
        candidate = os.path.join(folder, f"{stem} ({count}){extension}")
        count += 1
    return candidate


class Destinations:
    """Where each download is saved, by the author's choice.

    ``automatic`` is the path a download takes without a dialog (the
    author's folder, under a name no file has), or None to ask; a dialog
    opens in ``start_folder``, and ``chosen`` remembers where the author
    saved. The choice is read for each download, so a change in Settings
    holds from the next one.
    """

    def __init__(self, state_folder: Any = None):
        self.state_folder = Path(state_folder) if state_folder else None
        self._taken: set[str] = set()
        self._lock = threading.Lock()

    def choice(self) -> DownloadChoice:
        return read_choice(self.state_folder)

    def automatic(self, plan: SavePlan) -> Optional[str]:
        choice = self.choice()
        if choice.mode != FOLDER or not os.path.isdir(choice.folder):
            # A folder that has gone (a drive unplugged) is asked about.
            return None
        with self._lock:
            path = unique_path(choice.folder, plan.name, self._taken)
            self._taken.add(path)
        return path

    def start_folder(self, default: str = "") -> str:
        last = self.choice().last_folder
        return last if last and os.path.isdir(last) else default

    def chosen(self, path: str) -> None:
        if not self.state_folder or not path:
            return
        choice = self.choice()
        folder = os.path.dirname(str(path))
        if folder == choice.last_folder:
            return
        try:
            write_choice(self.state_folder, DownloadChoice(choice.mode, choice.folder, folder))
        except OSError:
            logging.getLogger(LOGGER_NAME).warning("Could not remember the download folder")


#: The window's choice, set by :func:`install`; it remembers nothing until then.
_destinations = Destinations()


def saved_script(path: str, automatic: bool) -> str:
    """The page call that says where a download went."""
    detail = {"name": os.path.basename(str(path)), "folder": os.path.dirname(str(path)),
              "automatic": bool(automatic)}
    return (f"window.dispatchEvent(new CustomEvent({json.dumps(SAVED_EVENT)}, "
            f"{{detail: {json.dumps(detail)}}}))")


def tell_page(window: Any, path: str, automatic: bool) -> None:
    """Say where a download went, off the UI thread: a script that waits on
    the window must never run on the thread the window draws on."""
    run = getattr(window, "run_js", None) or getattr(window, "evaluate_js", None)
    if run is None or not path:
        return

    def send():
        try:
            run(saved_script(path, automatic))
        except Exception:
            logging.getLogger(LOGGER_NAME).warning("The page was not told where a download went")

    threading.Thread(target=send, name="cartovox-download-saved", daemon=True).start()


def _discover_receipt(asset: str, path: Path, *, timeout: float = 30) -> dict | None:
    """Save dialogs choose a destination *before* the engine writes anything.

    These are small local assets. Check the exact bytes, including when a
    panel renamed the file or the webview wrote through a temporary file.
    A partial or failed transfer leaves the previous receipt alone.
    """
    from world import discover_catalogue, discover_downloads
    from world.web_assets import WebAssets

    row = next((item for item in discover_catalogue.load()["entries"]
                if item.get("style_file") == asset), None)
    if not row:
        return None
    bundled = WebAssets.default().read(asset)
    if not bundled:
        return None
    expected = bundled[0]
    deadline = time.monotonic() + timeout
    while True:
        matches = False
        try:
            if path.is_file() and path.stat().st_size == len(expected):
                with path.open("rb") as saved:
                    matches = saved.read(len(expected) + 1) == expected
        except OSError:
            pass  # the engine may still hold the file exclusively
        if matches:
            return {"id": row["id"], **discover_downloads.record(row["id"], destination=path)}
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.15)


def _destination(window: Any, path: str, automatic: bool, url: str) -> None:
    tell_page(window, path, automatic)
    if "/assets/discover/" not in url:
        return
    asset = urllib.parse.urlsplit(url).path.lstrip("/")
    if not asset.startswith("assets/discover/") or not asset.endswith(".cvxstyle"):
        return

    def verify():
        try:
            receipt = _discover_receipt(asset, Path(path))
            run = getattr(window, "run_js", None) or getattr(window, "evaluate_js", None)
            if receipt and run:
                run("window.dispatchEvent(new CustomEvent('cartovox:discover-downloaded', "
                    "{detail: " + json.dumps(receipt) + "}))")
        except Exception:
            logging.getLogger(LOGGER_NAME).warning("Could not report a Discover download")

    threading.Thread(target=verify, name="cartovox-discover-download", daemon=True).start()


# ---- Windows: WebView2 -----------------------------------------------------

def edge_download_starting(view: Any, sender: Any, args: Any, *, winforms: Any,
                           destinations: Optional[Destinations] = None) -> None:
    """``EdgeChrome.on_download_starting``: one save dialog per download,
    or none when the author saves into one folder."""
    destinations = destinations or _destinations
    window = getattr(view, "pywebview_window", None)
    operation = getattr(args, "DownloadOperation", None)
    default = str(args.ResultFilePath or "")
    url = str(getattr(operation, "Uri", "") or "")
    plan = save_plan(os.path.basename(default), str(getattr(operation, "MimeType", "") or ""), url)
    automatic = destinations.automatic(plan)
    if automatic:
        args.ResultFilePath = automatic
        _destination(window, automatic, True, url)
        return
    dialog = winforms.SaveFileDialog()
    folder = destinations.start_folder(os.path.dirname(default))
    if folder:
        dialog.InitialDirectory = folder
    localization = getattr(window, "localization", {}) or {}
    dialog.Filter = windows_filter(plan, localization.get("windows.fileFilter.allFiles", "All files"))
    dialog.FilterIndex = 1
    # The dialog adds the extension itself when the author types none, and
    # asks before it replaces a file of that name. Its New folder button
    # is there by default.
    dialog.AddExtension = True
    dialog.DefaultExt = plan.extension or ""
    dialog.OverwritePrompt = True
    dialog.RestoreDirectory = True
    dialog.FileName = plan.name
    if dialog.ShowDialog(getattr(view, "form", None)) == winforms.DialogResult.OK:
        path = chosen_path(str(dialog.FileName), plan)
        args.ResultFilePath = path
        destinations.chosen(path)
        _destination(window, path, False, url)
    else:
        args.Cancel = True


# ---- Linux: Qt WebEngine ---------------------------------------------------

def qt_download_requested(view: Any, download: Any, *, file_dialog: Any,
                          downloads_folder: str = "",
                          destinations: Optional[Destinations] = None) -> None:
    """``BrowserView.on_download_requested`` for a Qt 6 download request."""
    destinations = destinations or _destinations
    window = getattr(view, "pywebview_window", None)
    url = download.url()
    url = url.toString() if hasattr(url, "toString") else str(url)
    plan = save_plan(download.suggestedFileName() or download.downloadFileName(),
                     download.mimeType(), url)
    automatic = destinations.automatic(plan)
    if automatic:
        download.setDownloadDirectory(os.path.dirname(automatic))
        download.setDownloadFileName(os.path.basename(automatic))
        download.accept()
        _destination(window, automatic, True, url)
        return
    folder = destinations.start_folder(
        download.downloadDirectory() or downloads_folder or os.path.expanduser("~"))
    localization = getattr(view, "localization", {}) or {}
    dialog = file_dialog(view, localization.get("global.saveFile", "Save file"),
                         os.path.join(folder, plan.name), type_pattern(plan))
    dialog.setAcceptMode(file_dialog.AcceptMode.AcceptSave)
    if plan.extension:
        # Qt adds it to a name typed without one, before it checks for a
        # file to replace.
        dialog.setDefaultSuffix(plan.extension)
    dialog.selectFile(os.path.join(folder, plan.name))
    if not dialog.exec() or not dialog.selectedFiles():
        download.cancel()
        return
    path = chosen_path(dialog.selectedFiles()[0], plan)
    download.setDownloadDirectory(os.path.dirname(path))
    download.setDownloadFileName(os.path.basename(path))
    download.accept()
    destinations.chosen(path)
    _destination(window, path, False, url)


# ---- macOS: WKWebView ------------------------------------------------------

#: NSModalResponseOK.
_PANEL_OK = 1


def cocoa_save_path(panel: Any, plan: SavePlan, *, folder_url: Any = None,
                    content_type: Any = None) -> Optional[str]:
    """Ask ``panel`` (an NSSavePanel) where to save; None when cancelled.

    ``content_type`` is the UTType of the plan's extension: with it the panel
    adds the extension to a name typed without one, and asks before it
    swaps one the author typed for another.
    """
    if folder_url is not None:
        panel.setDirectoryURL_(folder_url)
    panel.setCanCreateDirectories_(True)
    panel.setNameFieldStringValue_(plan.name)
    if content_type is not None:
        panel.setAllowedContentTypes_([content_type])
        panel.setAllowsOtherFileTypes_(True)
    if panel.runModal() != _PANEL_OK:
        return None
    return chosen_path(str(panel.URL().path()), plan)


#: The save panel opens expanded, its folder browser and New Folder button
#: showing, until the author collapses one. The panel is drawn by a system
#: service that reads only the app's saved preferences (a registered default
#: stays in this process and was not seen), so these are saved, once, when
#: the app has none; the author's own collapse is saved over them.
EXPANDED_SAVE_PANEL = ("NSNavPanelExpandedStateForSaveMode", "NSNavPanelExpandedStateForSaveMode2")


def expand_save_panels(defaults: Any) -> list[str]:
    """Save the expanded state in ``defaults`` (NSUserDefaults) where the
    app has no state of its own; the keys it saved."""
    saved = []
    for key in EXPANDED_SAVE_PANEL:
        if defaults.objectForKey_(key) is None:
            defaults.setBool_forKey_(True, key)
            saved.append(key)
    return saved


def _cocoa_backend(cocoa: Any) -> None:
    """Replace the WKWebView download and navigation delegates."""
    AppKit, Foundation, WebKit = cocoa.AppKit, cocoa.Foundation, cocoa.WebKit
    BrowserView = cocoa.BrowserView
    import objc
    try:
        from UniformTypeIdentifiers import UTType
    except ImportError:  # pragma: no cover - present on every supported macOS
        UTType = None
    expand_save_panels(Foundation.NSUserDefaults.standardUserDefaults())

    def ask(suggested, response) -> tuple[Optional[str], bool]:
        """Where to save, and whether it was saved without asking."""
        content_type = str(response.MIMEType() or "") if response is not None else ""
        url = str(response.URL().absoluteString() or "") if response is not None and response.URL() else ""
        plan = save_plan(str(suggested or ""), content_type, url)
        automatic = _destinations.automatic(plan)
        if automatic:
            return automatic, True
        folder = _destinations.start_folder(Foundation.NSSearchPathForDirectoriesInDomains(
            Foundation.NSDownloadsDirectory, Foundation.NSUserDomainMask, True)[0])
        kind = UTType.typeWithFilenameExtension_(plan.extension) if UTType and plan.extension else None
        path = cocoa_save_path(AppKit.NSSavePanel.savePanel(), plan,
                               folder_url=Foundation.NSURL.fileURLWithPath_(folder),
                               content_type=kind)
        if path and os.path.isfile(path):
            # The panel has asked the author to replace it; a WKDownload
            # fails rather than write over a file that is there.
            os.remove(path)
        if path:
            _destinations.chosen(path)
        return path, False

    def window_of(download) -> Any:
        view = download.webView() if hasattr(download, "webView") else None
        instance = BrowserView.get_instance("webview", view) if view is not None else None
        return getattr(instance, "pywebview_window", None)

    class CartoVoxDownloadDelegate(BrowserView.DownloadDelegate):
        def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(
                self, download, response, suggested, handler):
            path, automatic = ask(suggested, response)
            handler(Foundation.NSURL.fileURLWithPath_(path) if path else None)
            if path:
                url = str(response.URL().absoluteString() or "") if response and response.URL() else ""
                _destination(window_of(download), path, automatic, url)

    class CartoVoxBrowserDelegate(BrowserView.BrowserDelegate):
        def webView_decidePolicyForNavigationResponse_decisionHandler_(
                self, webview, navigationResponse, decisionHandler):
            response = navigationResponse.response()
            headers = dict(response.allHeaderFields() or {}) if hasattr(response, "allHeaderFields") else {}
            disposition = next((str(value) for key, value in headers.items()
                                if str(key).lower() == "content-disposition"), "")
            if navigationResponse.canShowMIMEType() and not disposition.lower().startswith("attachment"):
                return objc.super(CartoVoxBrowserDelegate, self).webView_decidePolicyForNavigationResponse_decisionHandler_(
                    webview, navigationResponse, decisionHandler)
            # Downloaded by the web view itself, in the window's session,
            # through the same save panel as every other download.
            decisionHandler(getattr(WebKit, "WKNavigationResponsePolicyDownload", 2))

        def webView_navigationResponse_didBecomeDownload_(self, webview, navigationResponse, download):
            download.setDelegate_(BrowserView.DownloadDelegate.alloc().init().retain())

    BrowserView.DownloadDelegate = CartoVoxDownloadDelegate
    BrowserView.BrowserDelegate = CartoVoxBrowserDelegate


def _edge_backend(edgechromium: Any) -> None:
    winforms = edgechromium.WinForms

    def on_download_starting(self, sender, args):
        edge_download_starting(self, sender, args, winforms=winforms)

    edgechromium.EdgeChrome.on_download_starting = on_download_starting


def _qt_backend(qt: Any) -> None:
    file_dialog = qt.QFileDialog

    def downloads_folder() -> str:
        from qtpy.QtCore import QStandardPaths
        return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)

    def on_download_requested(self, download):
        qt_download_requested(self, download, file_dialog=file_dialog,
                              downloads_folder=downloads_folder())

    qt.BrowserView.on_download_requested = on_download_requested


def patch_backend(guilib: Any) -> Optional[str]:
    """Replace the save handlers of the backend pywebview chose; its name,
    or None when it is one CartoVox does not ship on."""
    if getattr(guilib, "_cartovox_downloads", False):
        return getattr(guilib, "_cartovox_downloads_backend", None)
    name = str(getattr(guilib, "__name__", "")).rsplit(".", 1)[-1]
    backend = None
    if name == "cocoa":
        _cocoa_backend(guilib)
        backend = "cocoa"
    elif name == "qt":
        _qt_backend(guilib)
        backend = "qt"
    elif name == "winforms" and getattr(guilib, "renderer", "") == "edgechromium":
        _edge_backend(sys.modules["webview.platforms.edgechromium"])
        backend = "edgechromium"
    guilib._cartovox_downloads = True
    guilib._cartovox_downloads_backend = backend
    return backend


def install(webview: Any, state_folder: Any = None) -> None:
    """Patch the backend as pywebview loads it, before any window exists.

    ``webview.start`` loads the backend through ``webview.initialize``; the
    handlers are replaced on the classes then, before the window's own
    objects are made from them. A pywebview whose backends no longer have
    these handlers keeps its own, and the log says so. ``state_folder``
    keeps where downloads go (:class:`Destinations`).
    """
    global _destinations
    if state_folder:
        _destinations = Destinations(state_folder)
    original = webview.initialize
    if getattr(original, "_cartovox_downloads", False):
        return

    def initialize(*args, **kwargs):
        guilib = original(*args, **kwargs)
        try:
            backend = patch_backend(guilib)
            logging.getLogger(LOGGER_NAME).info("Save dialogs: %s", backend or "pywebview's own")
        except Exception:
            logging.getLogger(LOGGER_NAME).exception(
                "Could not replace the save dialogs; pywebview's own are used")
        return guilib

    initialize._cartovox_downloads = True
    webview.initialize = initialize
