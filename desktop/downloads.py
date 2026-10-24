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
"""

from __future__ import annotations

import logging
import os
import sys
import urllib.parse
from dataclasses import dataclass
from typing import Any, Optional

from desktop.lifecycle import LOGGER_NAME
from world.download_names import download_name, name_extension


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


# ---- Windows: WebView2 -----------------------------------------------------

def edge_download_starting(view: Any, sender: Any, args: Any, *, winforms: Any) -> None:
    """``EdgeChrome.on_download_starting``: one save dialog per download."""
    operation = getattr(args, "DownloadOperation", None)
    default = str(args.ResultFilePath or "")
    plan = save_plan(os.path.basename(default), str(getattr(operation, "MimeType", "") or ""),
                     str(getattr(operation, "Uri", "") or ""))
    dialog = winforms.SaveFileDialog()
    if os.path.dirname(default):
        dialog.InitialDirectory = os.path.dirname(default)
    localization = getattr(getattr(view, "pywebview_window", None), "localization", {}) or {}
    dialog.Filter = windows_filter(plan, localization.get("windows.fileFilter.allFiles", "All files"))
    dialog.FilterIndex = 1
    # The dialog adds the extension itself when the author types none, and
    # asks before it replaces a file of that name.
    dialog.AddExtension = True
    dialog.DefaultExt = plan.extension or ""
    dialog.OverwritePrompt = True
    dialog.RestoreDirectory = True
    dialog.FileName = plan.name
    if dialog.ShowDialog(getattr(view, "form", None)) == winforms.DialogResult.OK:
        args.ResultFilePath = chosen_path(str(dialog.FileName), plan)
    else:
        args.Cancel = True


# ---- Linux: Qt WebEngine ---------------------------------------------------

def qt_download_requested(view: Any, download: Any, *, file_dialog: Any,
                          downloads_folder: str = "") -> None:
    """``BrowserView.on_download_requested`` for a Qt 6 download request."""
    url = download.url()
    plan = save_plan(download.suggestedFileName() or download.downloadFileName(),
                     download.mimeType(), url.toString() if hasattr(url, "toString") else str(url))
    folder = download.downloadDirectory() or downloads_folder or os.path.expanduser("~")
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
    panel.setNameFieldStringValue_(plan.name)
    if content_type is not None:
        panel.setAllowedContentTypes_([content_type])
        panel.setAllowsOtherFileTypes_(True)
    if panel.runModal() != _PANEL_OK:
        return None
    return chosen_path(str(panel.URL().path()), plan)


def _cocoa_backend(cocoa: Any) -> None:
    """Replace the WKWebView download and navigation delegates."""
    AppKit, Foundation, WebKit = cocoa.AppKit, cocoa.Foundation, cocoa.WebKit
    BrowserView = cocoa.BrowserView
    import objc
    try:
        from UniformTypeIdentifiers import UTType
    except ImportError:  # pragma: no cover - present on every supported macOS
        UTType = None

    def ask(suggested, response) -> Optional[str]:
        content_type = str(response.MIMEType() or "") if response is not None else ""
        url = str(response.URL().absoluteString() or "") if response is not None and response.URL() else ""
        plan = save_plan(str(suggested or ""), content_type, url)
        folder = Foundation.NSSearchPathForDirectoriesInDomains(
            Foundation.NSDownloadsDirectory, Foundation.NSUserDomainMask, True)[0]
        kind = UTType.typeWithFilenameExtension_(plan.extension) if UTType and plan.extension else None
        path = cocoa_save_path(AppKit.NSSavePanel.savePanel(), plan,
                               folder_url=Foundation.NSURL.fileURLWithPath_(folder),
                               content_type=kind)
        if path and os.path.isfile(path):
            # The panel has asked the author to replace it; a WKDownload
            # fails rather than write over a file that is there.
            os.remove(path)
        return path

    class CartoVoxDownloadDelegate(BrowserView.DownloadDelegate):
        def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(
                self, download, response, suggested, handler):
            path = ask(suggested, response)
            handler(Foundation.NSURL.fileURLWithPath_(path) if path else None)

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


def install(webview: Any) -> None:
    """Patch the backend as pywebview loads it, before any window exists.

    ``webview.start`` loads the backend through ``webview.initialize``; the
    handlers are replaced on the classes then, before the window's own
    objects are made from them. A pywebview whose backends no longer have
    these handlers keeps its own, and the log says so.
    """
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
