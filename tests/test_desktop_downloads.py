"""The desktop window's save dialogs keep every download's extension.

pywebview's own dialogs lost it (desktop/downloads.py says how on each
platform). These drive CartoVox's replacements with fakes shaped like the
objects each backend hands them: WebView2's DownloadStarting arguments and
WinForms' SaveFileDialog, Qt 6's QWebEngineDownloadRequest and QFileDialog,
and macOS's NSSavePanel. The real WKWebView and Qt WebEngine paths were also
driven on a Mac during the fix; Windows was not.
"""
import importlib.util
import logging
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import downloads
from desktop.downloads import (
    SavePlan, chosen_path, cocoa_save_path, edge_download_starting, patch_backend,
    qt_download_requested, save_plan, windows_filter,
)

ROOT = Path(__file__).resolve().parents[1]
FOLDER = os.path.join(os.sep, "home", "author", "Downloads")


@pytest.mark.parametrize("suggested, content_type, url, expected", [
    # WebKit and WebView2 suggest the page's download name.
    ("Ashen Reach - Relief", "image/png", "blob:http://127.0.0.1:8145/3f2a", "Ashen Reach - Relief.png"),
    ("ashen_render.zip", "application/zip", "http://127.0.0.1:8145/api/worlds/a/render-studio/download?name=r",
     "ashen_render.zip"),
    # Nothing suggested: an ordinary address's last part, never a blob's id
    # or a data URL.
    ("", "image/png", "http://127.0.0.1:8145/api/worlds/a/export/heightmap?bits=16", "heightmap.png"),
    ("", "image/png", "blob:http://127.0.0.1:8145/3f2a-77", "download.png"),
    ("", "image/png", "data:image/png;base64,iVBORw0KGgo=", "download.png"),
    ("map.jpg", "image/png", "", "map.jpg"),
])
def test_a_download_is_offered_under_its_name_with_its_extension(suggested, content_type, url, expected):
    assert save_plan(suggested, content_type, url).name == expected


@pytest.mark.parametrize("typed, expected", [
    ("my map", "my map.png"),
    ("my map.png", "my map.png"),
    ("my map.jpg", "my map.jpg"),
    ("Map v1.5", "Map v1.5.png"),
])
def test_a_name_the_author_types_keeps_the_extension(typed, expected):
    plan = SavePlan("Ashen Reach - Relief.png", "png")
    assert chosen_path(os.path.join(FOLDER, typed), plan) == os.path.join(FOLDER, expected)
    assert chosen_path(os.path.join(FOLDER, "notes"), SavePlan("notes", None)) == os.path.join(FOLDER, "notes")


def test_the_windows_filter_lists_the_files_own_type_first():
    assert windows_filter(SavePlan("a.png", "png"), "All files") == "PNG (*.png)|*.png|All files (*.*)|*.*"
    assert windows_filter(SavePlan("a", None), "Alle Dateien") == "Alle Dateien (*.*)|*.*"


# ---- Windows: WebView2 + WinForms ------------------------------------------

class FakeSaveFileDialog:
    """WinForms' SaveFileDialog; ``answer`` is what the author leaves in the
    name box when they press Save (None cancels)."""

    answer = None
    shown = []

    def __init__(self):
        self.FileName = ""

    def ShowDialog(self, owner):
        self.offered = self.FileName
        FakeSaveFileDialog.shown.append(self)
        if FakeSaveFileDialog.answer is None:
            return "Cancel"
        self.FileName = os.path.join(self.InitialDirectory, FakeSaveFileDialog.answer)
        return "OK"


WINFORMS = SimpleNamespace(SaveFileDialog=FakeSaveFileDialog, DialogResult=SimpleNamespace(OK="OK"))


def _edge_args(path, mime, uri="blob:http://127.0.0.1:8145/3f2a"):
    return SimpleNamespace(ResultFilePath=path, Cancel=False,
                           DownloadOperation=SimpleNamespace(MimeType=mime, Uri=uri))


@pytest.mark.parametrize("answer, expected", [(None, None), ("Ashen Reach - Relief.png", "Ashen Reach - Relief.png"),
                                              ("my map", "my map.png"), ("my map.jpg", "my map.jpg")])
def test_webview2_downloads_are_saved_with_their_extension(answer, expected):
    FakeSaveFileDialog.answer, FakeSaveFileDialog.shown = answer, []
    view = SimpleNamespace(form="form", pywebview_window=SimpleNamespace(
        localization={"windows.fileFilter.allFiles": "All files"}))
    args = _edge_args(os.path.join(FOLDER, "Ashen Reach - Relief.png"), "image/png")
    edge_download_starting(view, None, args, winforms=WINFORMS)
    dialog = FakeSaveFileDialog.shown[0]
    assert dialog.offered == "Ashen Reach - Relief.png"
    assert dialog.Filter == "PNG (*.png)|*.png|All files (*.*)|*.*"
    assert (dialog.FilterIndex, dialog.DefaultExt, dialog.AddExtension, dialog.OverwritePrompt) == (
        1, "png", True, True)
    assert dialog.InitialDirectory == FOLDER
    if expected is None:
        assert args.Cancel is True
    else:
        assert args.Cancel is False
        assert args.ResultFilePath == os.path.join(FOLDER, expected)


def test_webview2_names_a_download_webview2_left_without_an_extension():
    FakeSaveFileDialog.answer, FakeSaveFileDialog.shown = "Ashen render.zip", []
    args = _edge_args(os.path.join(FOLDER, "Ashen render"), "application/x-zip-compressed",
                      "http://127.0.0.1:8145/api/worlds/a/render-studio/download?name=r")
    edge_download_starting(SimpleNamespace(form=None), None, args, winforms=WINFORMS)
    assert FakeSaveFileDialog.shown[0].offered == "Ashen render.zip"
    assert FakeSaveFileDialog.shown[0].DefaultExt == "zip"


# ---- Linux: Qt WebEngine (Qt 6) ---------------------------------------------

class FakeDownloadRequest:
    """The parts of Qt 6's QWebEngineDownloadRequest the handler uses. Qt 6
    has no ``setPath``: pywebview's own handler called it and failed."""

    def __init__(self, suggested, mime, url, folder=FOLDER):
        self._suggested, self._mime, self._url, self._folder = suggested, mime, url, folder
        self.directory = self.file_name = None
        self.state = "requested"

    def suggestedFileName(self): return self._suggested
    def downloadFileName(self): return self._suggested
    def mimeType(self): return self._mime
    def url(self): return SimpleNamespace(toString=lambda: self._url, path=lambda: self._url)
    def downloadDirectory(self): return self._folder
    def setDownloadDirectory(self, folder): self.directory = folder
    def setDownloadFileName(self, name): self.file_name = name
    def accept(self): self.state = "accepted"
    def cancel(self): self.state = "cancelled"


class FakeFileDialog:
    """QFileDialog; ``answer`` is the name the author leaves when they press
    Save. Like Qt, a default suffix is added to a name typed without one."""

    AcceptMode = SimpleNamespace(AcceptSave="save")
    answer = None
    made = []

    def __init__(self, parent, title, start, name_filter):
        self.title, self.start, self.filter, self.suffix, self.selected = title, start, name_filter, "", start
        FakeFileDialog.made.append(self)

    def setAcceptMode(self, mode): self.mode = mode
    def setDefaultSuffix(self, suffix): self.suffix = suffix
    def selectFile(self, path): self.selected = path

    def exec(self):
        return FakeFileDialog.answer is not None

    def selectedFiles(self):
        return [os.path.join(os.path.dirname(self.selected), FakeFileDialog.answer)]


@pytest.mark.parametrize("suggested, mime, url, answer, expected", [
    ("Ashen Reach - Relief.png", "image/png", "blob:http://127.0.0.1:8145/3f2a", "Ashen Reach - Relief.png",
     "Ashen Reach - Relief.png"),
    ("map.png", "image/png", "blob:http://127.0.0.1:8145/3f2a", "my map", "my map.png"),
    ("drawn.png", "image/png", "data:image/png;base64,iVBORw0KGgo=", "drawn.png", "drawn.png"),
    ("", "application/zip", "http://127.0.0.1:8145/api/worlds/a/codex/zip", "zip.zip", "zip.zip"),
])
def test_qt_downloads_are_offered_by_name_and_saved_with_their_extension(suggested, mime, url, answer, expected):
    FakeFileDialog.answer, FakeFileDialog.made = answer, []
    download = FakeDownloadRequest(suggested, mime, url)
    qt_download_requested(SimpleNamespace(localization={"global.saveFile": "Save file"}), download,
                          file_dialog=FakeFileDialog)
    dialog = FakeFileDialog.made[0]
    # Offered under the page's or server's name, never the address.
    assert "blob:" not in dialog.start and "base64" not in dialog.start
    assert dialog.mode == "save" and dialog.suffix == os.path.splitext(expected)[1][1:]
    assert dialog.filter == f"{dialog.suffix.upper()} (*.{dialog.suffix})"
    assert (download.state, download.directory, download.file_name) == ("accepted", FOLDER, expected)


def test_a_cancelled_qt_save_cancels_the_download():
    FakeFileDialog.answer = None
    download = FakeDownloadRequest("map.png", "image/png", "blob:x")
    qt_download_requested(SimpleNamespace(), download, file_dialog=FakeFileDialog)
    assert download.state == "cancelled"


# ---- macOS: WKWebView + NSSavePanel -----------------------------------------

class FakePanel:
    def __init__(self, typed=None, ok=True):
        self.typed, self.ok, self.calls = typed, ok, []

    def setDirectoryURL_(self, url): self.calls.append(("directory", url))
    def setNameFieldStringValue_(self, name): self.name = name
    def setAllowedContentTypes_(self, types): self.calls.append(("types", types))
    def setAllowsOtherFileTypes_(self, allowed): self.calls.append(("others", allowed))
    def setCanCreateDirectories_(self, allowed): self.calls.append(("new folder", allowed))
    def runModal(self): return 1 if self.ok else 0

    def URL(self):
        return SimpleNamespace(path=lambda: os.path.join(FOLDER, self.typed or self.name))


def test_the_save_panel_offers_the_type_and_keeps_its_extension():
    panel = FakePanel()
    plan = save_plan("Ashen Reach - Relief", "image/png", "blob:x")
    assert cocoa_save_path(panel, plan, folder_url="downloads", content_type="public.png") == os.path.join(
        FOLDER, "Ashen Reach - Relief.png")
    assert panel.name == "Ashen Reach - Relief.png"
    assert ("types", ["public.png"]) in panel.calls and ("others", True) in panel.calls
    assert ("new folder", True) in panel.calls
    typed = FakePanel(typed="my map")
    assert cocoa_save_path(typed, plan) == os.path.join(FOLDER, "my map.png")
    assert cocoa_save_path(FakePanel(ok=False), plan) is None


# ---- choosing the backend ---------------------------------------------------

def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def test_the_qt_and_webview2_handlers_replace_pywebviews(monkeypatch):
    class BrowserView:
        def on_download_requested(self, download):
            raise AssertionError("pywebview's own handler ran")

    qt = _module("webview.platforms.qt", BrowserView=BrowserView, QFileDialog=FakeFileDialog)
    assert patch_backend(qt) == "qt"
    assert BrowserView.on_download_requested.__name__ == "on_download_requested"
    assert patch_backend(qt) == "qt"

    class EdgeChrome:
        def on_download_starting(self, sender, args):
            raise AssertionError("pywebview's own handler ran")

    edge = _module("webview.platforms.edgechromium", EdgeChrome=EdgeChrome, WinForms=WINFORMS)
    monkeypatch.setitem(sys.modules, "webview.platforms.edgechromium", edge)
    winforms = _module("webview.platforms.winforms", renderer="edgechromium")
    assert patch_backend(winforms) == "edgechromium"
    FakeSaveFileDialog.answer, FakeSaveFileDialog.shown = "my map", []
    args = _edge_args(os.path.join(FOLDER, "map.png"), "image/png")
    EdgeChrome().on_download_starting(None, args)
    assert args.ResultFilePath == os.path.join(FOLDER, "my map.png")
    assert patch_backend(_module("webview.platforms.gtk")) is None


def test_install_patches_the_backend_pywebview_loads_once():
    loaded = []

    class BrowserView:
        def on_download_requested(self, download):
            pass

    qt = _module("webview.platforms.qt", BrowserView=BrowserView, QFileDialog=FakeFileDialog)

    def initialize(gui=None):
        loaded.append(gui)
        return qt

    webview = SimpleNamespace(initialize=initialize)
    downloads.install(webview)
    wrapped = webview.initialize
    downloads.install(webview)
    assert webview.initialize is wrapped
    assert webview.initialize("qt") is qt and loaded == ["qt"]
    assert getattr(qt, "_cartovox_downloads_backend") == "qt"


def test_a_backend_that_cannot_be_patched_keeps_pywebviews_dialogs(caplog):
    broken = _module("webview.platforms.qt")
    webview = SimpleNamespace(initialize=lambda gui=None: broken)
    downloads.install(webview)
    with caplog.at_level(logging.ERROR):
        assert webview.initialize() is broken
    assert "pywebview's own are used" in caplog.text


def test_the_launcher_installs_the_save_dialogs_before_the_window_starts():
    source = (ROOT / "desktop" / "launcher.py").read_text(encoding="utf-8")
    allow = source.index('webview.settings["ALLOW_DOWNLOADS"] = True')
    assert allow < source.index("install_save_dialogs(webview, session.app_data_dir)", allow) \
        < source.index("webview.create_window", allow)


def test_pywebview_still_has_the_handlers_cartovox_replaces():
    spec = importlib.util.find_spec("webview")
    if spec is None or not spec.submodule_search_locations:
        pytest.skip("pywebview is not installed in this environment")
    package = Path(list(spec.submodule_search_locations)[0])
    platforms = package / "platforms"
    assert "guilib = initialize(gui)" in (package / "__init__.py").read_text(encoding="utf-8")
    cocoa = (platforms / "cocoa.py").read_text(encoding="utf-8")
    assert "BrowserView.DownloadDelegate.alloc()" in cocoa
    assert "BrowserView.BrowserDelegate.alloc()" in cocoa
    assert "download_decideDestinationUsingResponse_suggestedFilename_completionHandler_" in cocoa
    assert "downloadRequested.connect(self.on_download_requested)" in (
        platforms / "qt.py").read_text(encoding="utf-8")
    edge = (platforms / "edgechromium.py").read_text(encoding="utf-8")
    assert "DownloadStarting += self.on_download_starting" in edge
    assert "import System.Windows.Forms as WinForms" in edge
