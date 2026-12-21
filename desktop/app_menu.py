"""The macOS menu bar: File, Edit, View, Window and Help, wired to the app.

pywebview's own bar is About, Hide and Quit, Cut/Copy/Paste/Select All and
one Full Screen item: no Undo, no Window menu, no Help, and nothing of
CartoVox. This one is what a creative app on a Mac is expected to carry,
and every item does what an existing control does:

* ``page:<id>`` runs a command-palette command (or one of the few
  ``menu:`` commands web/desktop-shell.js adds), so the menu has no
  second implementation of anything;
* ``shell:<name>`` is a native action the launcher owns (zoom, the About
  panel, folders, Discord, opening a project file);
* ``sel:<selector>`` goes up the responder chain as AppKit's own items do
  (undo:, copy:, toggleFullScreen:, performMiniaturize:, terminate:).

The page translates the labels (``labels``) and lists the recent worlds
(``recent``) through the bridge's ``sync_shell``; the bar is then rebuilt.

Windows and Linux keep no menu bar: a classic menu strip across the top
of the dark window is chrome the command palette already covers.

Nothing here may block the UI thread: a menu item runs on it, so anything
that waits on the window (evaluate_js, a dialog) goes to its own thread.

On Windows the reverse holds too: nothing off the UI thread may touch the
WebView2 control, not even to read a property. Python.NET keeps the
interpreter lock through a property read, and WebView2 answers a read
from another thread by calling into the UI thread first; the UI thread,
in a page event of its own, waits for that lock. Both waited forever, and
Delta V16 froze at launch on testers' Windows machines (Windows marked
the window "Not responding") as the page asked for its remembered zoom.
Every control access is posted to the UI thread with ``BeginInvoke``,
which never waits for it.
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Callable, Iterable, Optional

from desktop.version import APP_VERSION

LOGGER_NAME = "cartovox.desktop"
SEPARATOR = None
RECENT = "recent"
MAX_RECENT = 10

#: Modifier names to AppKit's flags (NSEventModifierFlag*).
_MODIFIERS = {"shift": 1 << 17, "ctrl": 1 << 18, "alt": 1 << 19, "cmd": 1 << 20}


def item(label: str, action: str, key: str = "", modifiers: str = "cmd") -> dict:
    return {"label": label, "action": action, "key": key, "modifiers": modifiers if key else ""}


#: (menu title, its items). The first menu is the application menu.
MENU = (
    ("CartoVox", (
        item("About CartoVox", "shell:about"),
        SEPARATOR,
        item("Start screen", "page:menu:start"),
        item("Settings…", "page:menu:settings", ","),
        SEPARATOR,
        item("Services", "services"),
        SEPARATOR,
        item("Hide CartoVox", "sel:hide:", "h"),
        item("Hide Others", "sel:hideOtherApplications:", "h", "cmd+alt"),
        item("Show All", "sel:unhideAllApplications:"),
        SEPARATOR,
        item("Quit CartoVox", "sel:terminate:", "q"),
    )),
    ("File", (
        item("New World", "page:menu:new-world", "n"),
        item("Open World…", "page:menu:open-world", "o"),
        item("Open Recent", RECENT),
        SEPARATOR,
        item("Import a Map…", "page:act:import", "i", "cmd+shift"),
        item("Draw a World", "page:act:draw"),
        item("Import Project Backup…", "shell:open-project"),
        SEPARATOR,
        item("Back up world", "page:menu:backup"),
        item("Export", "page:menu:export"),
        item("Show Worlds Folder", "shell:worlds-folder"),
        SEPARATOR,
        item("Close Window", "sel:performClose:", "w"),
    )),
    ("Edit", (
        item("Undo", "sel:undo:", "z"),
        item("Redo", "sel:redo:", "z", "cmd+shift"),
        SEPARATOR,
        item("Cut", "sel:cut:", "x"),
        item("Copy", "sel:copy:", "c"),
        item("Paste", "sel:paste:", "v"),
        item("Select All", "sel:selectAll:", "a"),
    )),
    ("View", (
        item("Command Palette…", "page:menu:palette", "k"),
        item("Start screen", "page:act:start-screen", "h", "cmd+shift"),
        SEPARATOR,
        item("Create", "page:menu:workspace:create", "1"),
        item("World", "page:menu:workspace:world", "2"),
        item("Write", "page:menu:workspace:write", "3"),
        item("Library", "page:menu:workspace:home", "4"),
        item("Discover", "page:menu:workspace:discover"),
        item("Make", "page:menu:workspace:make", "5"),
        SEPARATOR,
        item("Interface zoom in", "shell:zoom-in", "="),
        item("Interface zoom out", "shell:zoom-out", "-"),
        item("Interface zoom 100%", "shell:zoom-reset", "0"),
        SEPARATOR,
        item("Enter Full Screen", "sel:toggleFullScreen:", "f", "cmd+ctrl"),
    )),
    ("Window", (
        item("Minimize", "sel:performMiniaturize:", "m"),
        item("Zoom", "sel:performZoom:"),
        SEPARATOR,
        item("Bring All to Front", "sel:arrangeInFront:"),
    )),
    ("Help", (
        item("CartoVox Manual", "page:act:help", "?"),
        item("Take the Tool Tour", "page:act:tour"),
        item("Your First World in Ten Minutes", "page:act:tutorial"),
        item("Resume the Tutorial", "page:act:tutorial-resume"),
        item("What’s new in CartoVox {version}", "page:act:whats-new"),
        item("Keyboard Shortcuts", "page:act:keys"),
        SEPARATOR,
        item("Check for updates", "page:menu:check-updates"),
        item("Ask on Discord…", "shell:discord"),
        item("Create Diagnostics Bundle", "shell:diagnostics"),
        item("Show Logs Folder", "shell:logs-folder"),
    )),
)

#: Page zoom steps, as a browser's.
ZOOM_STEPS = (0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
#: Each zoom action, as a step for next_zoom.
ZOOM_ACTIONS = {"shell:zoom-in": 1, "shell:zoom-out": -1, "shell:zoom-reset": 0}


EDIT_LABELS = {
    "terrain": ("Undo terrain edit", "Redo terrain edit"),
    "drawing": ("Undo drawing edit", "Redo drawing edit"),
    "canvas": ("Undo stroke",),
}


def contextual_item(entry, state):
    """Only send a keystroke to the page when a specific editor owns it."""
    if entry is None:
        return None
    action = entry["action"]
    if action in ("page:menu:backup", "page:menu:export") and not state.get("world"):
        return None
    if action == "page:act:tutorial-resume" and not state.get("tutorial"):
        return None
    target = state.get("edit")
    if target in EDIT_LABELS and action in ("sel:undo:", "sel:redo:"):
        index = int(action == "sel:redo:")
        if index >= len(EDIT_LABELS[target]):
            return None
        return {**entry, "label": EDIT_LABELS[target][index],
                "action": f"page:menu:{target}:{action[4:-1]}"}
    return entry


def labels() -> list[str]:
    """Every English label in the bar, for the page to translate."""
    found = ["Scene · Players", "Tabletop · Players", "Tabletop · GM"]
    found.extend(label for pair in EDIT_LABELS.values() for label in pair)
    for title, items in MENU:
        found.append(title)
        found.extend(entry["label"] for entry in items if entry)
    return list(dict.fromkeys(found))


def next_zoom(current: float, step: int) -> float:
    """The zoom one step in from ``current`` (``step`` is +1, -1 or 0 to reset)."""
    if step == 0:
        return 1.0
    if step > 0:
        return next((zoom for zoom in ZOOM_STEPS if zoom > current + 1e-6), ZOOM_STEPS[-1])
    return next((zoom for zoom in reversed(ZOOM_STEPS) if zoom < current - 1e-6), ZOOM_STEPS[0])


def clean_recent(recent: Iterable) -> list[dict]:
    """At most ten {id, name} rows, as the page sent them."""
    rows = []
    for row in recent or ():
        if not isinstance(row, dict) or not row.get("id"):
            continue
        world_id = str(row["id"])[:120]
        name = " ".join(str(row.get("name") or world_id).split())[:80]
        rows.append({"id": world_id, "name": name})
        if len(rows) == MAX_RECENT:
            break
    names = [row["name"].casefold() for row in rows]
    for row in rows:
        if names.count(row["name"].casefold()) > 1:
            row["name"] += " — " + row["id"]
    return rows


def clean_labels(given) -> dict[str, str]:
    """The page's translations, only for labels the bar has."""
    known = set(labels())
    if not isinstance(given, dict):
        return {}
    return {key: " ".join(str(value).split())[:60]
            for key, value in given.items()
            if key in known and isinstance(value, str) and value.strip()}


def supported(platform: Optional[str] = None) -> bool:
    return (platform or sys.platform) == "darwin"


class MacMenuBar:
    """Builds the bar with AppKit and sends each choice to ``dispatch``.

    ``dispatch(action)`` is called on the UI thread for ``shell:`` actions
    listed in ``ui_thread_actions`` and on a fresh thread for the rest.
    """

    ui_thread_actions = frozenset({"shell:about", "shell:zoom-in", "shell:zoom-out",
                                   "shell:zoom-reset"})

    def __init__(self, dispatch: Callable[[str], object], *, updates: bool = False):
        self._dispatch = dispatch
        self._updates = updates
        self._labels: dict[str, str] = {}
        self._recent: list[dict] = []
        self._context = {}
        self._target = None
        self._signature = None

    def update(self, labels_: Optional[dict] = None, recent: Optional[list] = None,
               context: Optional[dict] = None) -> None:
        """Rebuild with new translations or recent worlds, if either changed."""
        if labels_ is not None:
            self._labels = clean_labels(labels_)
        if recent is not None:
            self._recent = clean_recent(recent)
        if context is not None:
            self._context = context
        signature = (tuple(sorted(self._context.items())), tuple(sorted(self._labels.items())),
                     tuple((row["id"], row["name"]) for row in self._recent))
        if signature == self._signature:
            return
        self._signature = signature
        from PyObjCTools import AppHelper
        AppHelper.callAfter(self._install)

    def chosen(self, action: str) -> None:
        if action in self.ui_thread_actions:
            self._run(action)
        else:
            threading.Thread(target=self._run, args=(action,), name="cartovox-menu",
                             daemon=True).start()

    def _run(self, action: str) -> None:
        try:
            self._dispatch(action)
        except Exception:
            logging.getLogger(LOGGER_NAME).exception("Menu action %s failed", action)

    def _text(self, label: str) -> str:
        return self._labels.get(label) or label

    def _install(self) -> None:
        try:
            import AppKit
            app = AppKit.NSApplication.sharedApplication()
            if self._target is None:
                self._target = _menu_target_class().alloc().init()
                self._target.bar = self
            bar = AppKit.NSMenu.alloc().init()
            for index, (title, items) in enumerate(MENU):
                menu = AppKit.NSMenu.alloc().initWithTitle_(self._text(title))
                holder = AppKit.NSMenuItem.alloc().init()
                holder.setTitle_(self._text(title))
                holder.setSubmenu_(menu)
                bar.addItem_(holder)
                for entry in items:
                    selected = contextual_item(entry, self._context)
                    if entry is None or selected:
                        self._add(AppKit, app, menu, selected)
                if title == "Window":
                    app.setWindowsMenu_(menu)
                elif title == "Help":
                    app.setHelpMenu_(menu)
            app.setMainMenu_(bar)
        except Exception:
            logging.getLogger(LOGGER_NAME).exception("Could not build the menu bar")

    def _add(self, AppKit, app, menu, entry) -> None:
        if entry is SEPARATOR:
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            return
        action = entry["action"]
        title = (entry["label"] if action.startswith("page:world:") else
                 self._text(entry["label"]).replace("{version}", APP_VERSION))
        if action == "page:menu:check-updates" and not self._updates:
            return
        if action == "services":
            services = AppKit.NSMenu.alloc().initWithTitle_(title)
            holder = menu.addItemWithTitle_action_keyEquivalent_(title, None, "")
            holder.setSubmenu_(services)
            app.setServicesMenu_(services)
            return
        if action == RECENT:
            recent = AppKit.NSMenu.alloc().initWithTitle_(title)
            holder = menu.addItemWithTitle_action_keyEquivalent_(title, None, "")
            holder.setSubmenu_(recent)
            for row in self._recent:
                self._add(AppKit, app, recent, item(row["name"], f"page:world:{row['id']}"))
            holder.setEnabled_(bool(self._recent))
            return
        if action.startswith("sel:"):
            native = menu.addItemWithTitle_action_keyEquivalent_(title, action[4:], entry["key"])
        else:
            native = menu.addItemWithTitle_action_keyEquivalent_(
                title, "menuAction:", entry["key"])
            native.setTarget_(self._target)
            native.setRepresentedObject_(action)
        if entry["key"]:
            mask = 0
            for name in entry["modifiers"].split("+"):
                mask |= _MODIFIERS.get(name, 0)
            native.setKeyEquivalentModifierMask_(mask)


_TARGET_CLASS = None


def _menu_target_class():
    """The Objective-C object each CartoVox item targets (defined once)."""
    global _TARGET_CLASS
    if _TARGET_CLASS is None:
        import AppKit

        class CartoVoxMenuTarget(AppKit.NSObject):
            bar = None

            def menuAction_(self, sender):
                action = sender.representedObject()
                if self.bar is not None and action:
                    self.bar.chosen(str(action))

        _TARGET_CLASS = CartoVoxMenuTarget
    return _TARGET_CLASS


def saved_zoom(value) -> float:
    """A zoom read back from disk (or reported by Windows' own Ctrl+wheel),
    within the steps' range; 1.0 when it is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return 1.0
    return round(min(max(float(value), ZOOM_STEPS[0]), ZOOM_STEPS[-1]), 3)


def set_page_zoom(window, zoom: float, platform: Optional[str] = None) -> bool:
    """Zoom the whole page as a browser does, on the window's own thread.

    macOS: WKWebView pageZoom (macOS 11+). Windows: the WebView2 control's
    ZoomFactor. Linux: Qt WebEngine's zoomFactor. Callable from any thread.
    """
    platform = platform or sys.platform
    zoom = float(zoom)
    try:
        if platform == "darwin":
            from webview.platforms.cocoa import BrowserView
            view = BrowserView.instances.get(window.uid)
            if view is None or not hasattr(view.webview, "setPageZoom_"):
                return False
            if threading.current_thread() is threading.main_thread():
                view.webview.setPageZoom_(zoom)
            else:
                from PyObjCTools import AppHelper
                AppHelper.callAfter(view.webview.setPageZoom_, zoom)
            return True
        if platform == "win32":
            control = _webview2_control(window)
            if control is None:
                return False

            def _apply():
                try:
                    control.ZoomFactor = zoom
                except Exception:
                    logging.getLogger(LOGGER_NAME).exception("Could not zoom the page")

            # Posted, never waited on, and the control is touched only there.
            return _on_ui_thread(window, _apply)
        if platform.startswith("linux"):
            from qtpy import QtCore
            from webview.platforms.qt import BrowserView
            view = BrowserView.instances.get(window.uid)
            if view is None:
                return False
            QtCore.QTimer.singleShot(0, view, lambda: view.webview.setZoomFactor(zoom))
            return True
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("Could not zoom the page")
    return False


def watch_native_zoom(window, noted: Callable[[float], object],
                      platform: Optional[str] = None) -> bool:
    """Windows zooms the page itself on Ctrl+wheel (and a touchpad's pinch);
    tell ``noted`` what it became so the zoom is remembered too. False when
    there is no control to follow yet (the window is still being made)."""
    if (platform or sys.platform) != "win32":
        return False
    control = _webview2_control(window)
    if control is None:
        return False

    def _attach():
        # On the UI thread, where the event is raised and its value read too.
        try:
            control.ZoomFactorChanged += lambda *_args: noted(float(control.ZoomFactor))
        except Exception:
            logging.getLogger(LOGGER_NAME).exception("Could not follow the page's zoom")

    return _on_ui_thread(window, _attach)


def raise_window(window) -> bool:
    """Bring the Windows window above the others (a topmost flick), on its
    own thread: pywebview sets ``TopMost`` from the calling thread, which
    waits on the UI thread while holding the interpreter lock."""
    try:
        from webview.platforms.winforms import BrowserView
        form = BrowserView.instances.get(window.uid)
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("The Windows window cannot be reached")
        return False
    if form is None:
        return False

    def _raise():
        try:
            form.TopMost = True
            form.TopMost = False
            form.Activate()
        except Exception:
            logging.getLogger(LOGGER_NAME).exception("Could not bring the window forward")

    return _on_ui_thread(window, _raise)


def _webview2_control(window):
    """The window's WebView2 control (Windows), found without touching it:
    only pywebview's own Python attributes are read here."""
    try:
        from webview.platforms.winforms import BrowserView
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("The Windows window cannot be reached")
        return None
    form = BrowserView.instances.get(window.uid)
    return getattr(getattr(form, "browser", None), "webview", None)


def _on_ui_thread(window, work: Callable[[], object]) -> bool:
    """Post ``work`` to the Windows window's UI thread and return at once.

    ``BeginInvoke``, not ``Invoke``: a caller that waited would hang with
    the UI thread whenever the page or the window keeps it busy. False when
    the window is gone or has no handle yet.
    """
    try:
        from System import Func, Type  # type: ignore[import-not-found]
        from webview.platforms.winforms import BrowserView
        form = BrowserView.instances.get(window.uid)
        if form is None:
            return False
        form.BeginInvoke(Func[Type](work))
        return True
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("Could not reach the window's own thread")
        return False


def show_about_panel(name: str, release: str, version: str) -> None:
    import AppKit
    from desktop.version import APP_AUTHOR, APP_COPYRIGHT, APP_LICENCE
    app = AppKit.NSApplication.sharedApplication()
    app.orderFrontStandardAboutPanelWithOptions_({
        "ApplicationName": name, "ApplicationVersion": release, "Version": version,
        "Copyright": f"Created by {APP_AUTHOR}\n{APP_COPYRIGHT}\n"
                     f"Free software under the {APP_LICENCE}."})
    app.activateIgnoringOtherApps_(True)


def accept_opened_files(on_paths: Callable[[list[str]], object]) -> bool:
    """Take the files Finder or the Dock hands the app (double-click, drop).

    pywebview's application delegate has no ``application:openFiles:``, so
    a double-clicked project reached nothing. The method is added to that
    delegate class before the app starts, so the launch's own file comes
    through it too. ``on_paths`` runs on its own thread.
    """
    try:
        import objc
        from webview.platforms.cocoa import BrowserView
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("Opened files cannot be taken on this Mac")
        return False

    def application_openFiles_(self, app, filenames):
        paths = [str(name) for name in (filenames or ())]
        threading.Thread(target=on_paths, args=(paths,), name="cartovox-open-files",
                         daemon=True).start()
        app.replyToOpenOrPrint_(0)  # NSApplicationDelegateReplySuccess

    try:
        objc.classAddMethods(BrowserView.AppDelegate, [objc.selector(
            application_openFiles_, selector=b"application:openFiles:", signature=b"v@:@@")])
        return True
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("Could not take opened files")
        return False
