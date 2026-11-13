"""Windows: the WebView2 control is touched only on the window's UI thread.

Delta V16 froze at launch on testers' Windows machines. The page asked the
shell for its remembered zoom through the bridge, and the shell read the
control's ``ZoomFactor`` from the bridge's thread. Python.NET holds the
interpreter lock through a property read, and WebView2 answers a read from
another thread by calling into the UI thread first; the UI thread, busy with
a page event of its own, was waiting for that lock. These fakes stand in for
WinForms: the control fails any access off its UI thread, and the UI thread
can be held busy to prove a caller never waits on it.
"""

import queue
import sys
import threading
import types

import pytest

from desktop import app_menu


class UiThread:
    def __init__(self):
        self.work = queue.Queue()
        self.ident = None
        self.thread = threading.Thread(target=self._run, name="fake-ui", daemon=True)
        self.thread.start()
        self._ready = threading.Event()
        self.work.put(lambda: self._ready.set())
        assert self._ready.wait(5)

    def _run(self):
        self.ident = threading.get_ident()
        while True:
            item = self.work.get()
            if item is None:
                return
            item()

    def check(self):
        if threading.get_ident() != self.ident:
            raise AssertionError("the WebView2 control was touched off the UI thread")

    def hold(self) -> threading.Event:
        """Keep the UI thread busy until the returned event is set."""
        release = threading.Event()
        self.work.put(lambda: release.wait(10))
        return release

    def drain(self):
        done = threading.Event()
        self.work.put(done.set)
        assert done.wait(5)

    def stop(self):
        self.work.put(None)
        self.thread.join(5)


class ZoomEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class Control:
    def __init__(self, ui):
        self.ui = ui
        self._zoom = 1.0
        self._changed = ZoomEvent()

    @property
    def ZoomFactor(self):
        self.ui.check()
        return self._zoom

    @ZoomFactor.setter
    def ZoomFactor(self, value):
        self.ui.check()
        self._zoom = value
        for handler in self._changed.handlers:
            handler(self, None)

    @property
    def ZoomFactorChanged(self):
        self.ui.check()
        return self._changed

    @ZoomFactorChanged.setter
    def ZoomFactorChanged(self, value):
        self.ui.check()
        self._changed = value


class Form:
    def __init__(self, ui):
        self.ui = ui
        self.browser = types.SimpleNamespace(webview=Control(ui))
        self._topmost = []
        self.activated = 0

    def BeginInvoke(self, work):
        self.ui.work.put(work)

    def Invoke(self, work):
        done = threading.Event()
        self.ui.work.put(lambda: (work(), done.set()))
        done.wait()

    @property
    def TopMost(self):
        self.ui.check()
        return bool(self._topmost and self._topmost[-1])

    @TopMost.setter
    def TopMost(self, value):
        self.ui.check()
        self._topmost.append(value)

    def Activate(self):
        self.ui.check()
        self.activated += 1


class _Generic:
    def __getitem__(self, _kind):
        return lambda work: work


@pytest.fixture
def windows(monkeypatch):
    ui = UiThread()
    form = Form(ui)
    winforms = types.ModuleType("webview.platforms.winforms")
    winforms.BrowserView = types.SimpleNamespace(instances={"main": form})
    system = types.ModuleType("System")
    system.Func, system.Type = _Generic(), object
    monkeypatch.setitem(sys.modules, "webview.platforms.winforms", winforms)
    monkeypatch.setitem(sys.modules, "System", system)
    yield ui, form, types.SimpleNamespace(uid="main")
    ui.stop()


def _from_another_thread(call, timeout=2.0):
    """Run ``call`` as the bridge would; its answer, or a failure if it waited."""
    answer = {}
    thread = threading.Thread(target=lambda: answer.setdefault("value", call()), daemon=True)
    thread.start()
    thread.join(timeout)
    assert not thread.is_alive(), "the caller waited on a busy UI thread"
    return answer["value"]


def test_the_remembered_zoom_reaches_a_busy_window_without_waiting_on_it(windows):
    ui, form, window = windows
    release = ui.hold()
    assert _from_another_thread(lambda: app_menu.set_page_zoom(window, 1.25, "win32")) is True
    release.set()
    ui.drain()
    assert form.browser.webview._zoom == 1.25


def test_windows_own_zoom_is_followed_from_the_ui_thread(windows):
    ui, form, window = windows
    noted = []
    release = ui.hold()
    _from_another_thread(lambda: app_menu.watch_native_zoom(window, noted.append, "win32"))
    release.set()
    ui.drain()
    # Ctrl+wheel: WebView2 changes the zoom and raises the event on the UI thread.
    form.BeginInvoke(lambda: setattr(form.browser.webview, "ZoomFactor", 1.5))
    ui.drain()
    assert noted == [1.5]


def test_a_second_launch_raises_the_window_on_its_own_thread(windows):
    ui, form, window = windows
    release = ui.hold()
    assert _from_another_thread(lambda: app_menu.raise_window(window)) is True
    release.set()
    ui.drain()
    assert form._topmost == [True, False] and form.activated == 1


def test_a_window_that_is_gone_is_not_zoomed(windows):
    _ui, _form, _window = windows
    gone = types.SimpleNamespace(uid="closed")
    assert app_menu.set_page_zoom(gone, 1.1, "win32") is False
    assert app_menu.raise_window(gone) is False


def test_the_loaded_page_starts_following_windows_zoom_once(windows, tmp_path):
    from desktop.api import DesktopApi
    from desktop.launcher import DesktopShell
    ui, form, window = windows
    instances = sys.modules["webview.platforms.winforms"].BrowserView.instances
    session = types.SimpleNamespace(app_data_dir=tmp_path / "state", log_path=tmp_path / "log",
                                    url="http://127.0.0.1:1", active_jobs=lambda: [])
    api = DesktopApi(session, path_opener=lambda _path: None, url_opener=lambda _url: True)
    shell = DesktopShell(window, session, api, platform="win32")
    # The GUI loop has started but the window is not made yet.
    instances.pop("main")
    shell._follow_native_zoom()
    assert shell._following_zoom is False
    instances["main"] = form
    assert _from_another_thread(lambda: api.zoom_page("restore")) == {"ok": True, "zoom": 1.0}
    api.zoom_page("restore")
    ui.drain()
    assert len(form.browser.webview._changed.handlers) == 1
