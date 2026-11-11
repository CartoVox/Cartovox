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
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Callable, Iterable, Optional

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
        SEPARATOR,
        item("Create", "page:menu:workspace:create", "1"),
        item("World", "page:menu:workspace:world", "2"),
        item("Write", "page:menu:workspace:write", "3"),
        item("Library", "page:menu:workspace:home", "4"),
        item("Make", "page:menu:workspace:make", "5"),
        SEPARATOR,
        item("Zoom In", "shell:zoom-in", "="),
        item("Zoom Out", "shell:zoom-out", "-"),
        item("Actual Size", "shell:zoom-reset", "0"),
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
        item("Keyboard Shortcuts", "page:act:keys"),
        SEPARATOR,
        item("Ask on Discord…", "shell:discord"),
        item("Create Diagnostics Bundle", "shell:diagnostics"),
        item("Show Logs Folder", "shell:logs-folder"),
    )),
)

#: Page zoom steps, as a browser's.
ZOOM_STEPS = (0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)


def labels() -> list[str]:
    """Every English label in the bar, for the page to translate."""
    found = []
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

    def __init__(self, dispatch: Callable[[str], object]):
        self._dispatch = dispatch
        self._labels: dict[str, str] = {}
        self._recent: list[dict] = []
        self._target = None
        self._signature = None

    def update(self, labels_: Optional[dict] = None, recent: Optional[list] = None) -> None:
        """Rebuild with new translations or recent worlds, if either changed."""
        if labels_ is not None:
            self._labels = clean_labels(labels_)
        if recent is not None:
            self._recent = clean_recent(recent)
        signature = (tuple(sorted(self._labels.items())),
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
                    self._add(AppKit, app, menu, entry)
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
        title, action = self._text(entry["label"]), entry["action"]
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


def set_page_zoom(window, zoom: float) -> bool:
    """Zoom the whole page as a browser does (WKWebView pageZoom, macOS 11+)."""
    try:
        from webview.platforms.cocoa import BrowserView
        view = BrowserView.instances.get(window.uid)
        if view is None or not hasattr(view.webview, "setPageZoom_"):
            return False
        view.webview.setPageZoom_(float(zoom))
        return True
    except Exception:
        logging.getLogger(LOGGER_NAME).exception("Could not zoom the page")
        return False


def show_about_panel(name: str, release: str, version: str) -> None:
    import AppKit
    app = AppKit.NSApplication.sharedApplication()
    app.orderFrontStandardAboutPanelWithOptions_({
        "ApplicationName": name, "ApplicationVersion": release, "Version": version})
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
