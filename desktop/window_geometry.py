"""The main window opens where and as large as it was last closed.

It used to open at 1440x900 every time: larger than a 1366x768 laptop's
screen, and never where the author had put it. A creative desktop app
(an editor, a 3D suite) reopens as it was left, so this one does too.

The window's own ``resized``, ``moved``, ``maximized`` and ``restored``
events keep the last geometry in memory; it is written to
``window.json`` in the app's state folder once the window has closed.
Nothing here asks the window anything: on macOS a property read can wait
on the UI thread (see ``_close_with_saved_tracing`` in launcher.py), so
the geometry is only ever what the events reported.

The page zoom (View > Zoom In, Ctrl/Cmd +) is kept in the same file, so
the window also opens at the zoom it was left at.

A saved geometry is taken only if it is still sensible: at least the
minimum size, no larger than the largest screen, and on some screen
(a window saved on a monitor since unplugged opens centred instead).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from world import windows_safe

FILENAME = "window.json"
# How much of the window must lie on a screen for its saved place to count.
MIN_VISIBLE = 120
# A first window's share of the screen when its default would not fit.
FIRST_SHARE = 0.92


def _screens(screens: Optional[Iterable[Any]]) -> list[tuple[int, int, int, int]]:
    """Each screen as (x, y, width, height), skipping any that cannot be read."""
    rows = []
    for screen in screens or ():
        try:
            row = tuple(int(getattr(screen, name, 0) or 0) for name in ("x", "y", "width", "height"))
        except (TypeError, ValueError):
            continue
        if row[2] > 0 and row[3] > 0:
            rows.append(row)
    return rows


def _number(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def window_options(saved: Mapping[str, Any] | None, screens: Optional[Iterable[Any]],
                   default: tuple[int, int], minimum: tuple[int, int]) -> dict[str, Any]:
    """The size, place and state to open the window with."""
    shown = _screens(screens)
    widest = max((row[2] for row in shown), default=0)
    tallest = max((row[3] for row in shown), default=0)

    def fit(width: int, height: int) -> tuple[int, int]:
        if widest and tallest:
            width = min(width, widest)
            height = min(height, tallest)
        return max(width, minimum[0]), max(height, minimum[1])

    saved = saved if isinstance(saved, Mapping) else {}
    width, height = _number(saved.get("width")), _number(saved.get("height"))
    if width is None or height is None or width < minimum[0] or height < minimum[1]:
        # No usable saved size: the default, or most of the screen when the
        # default is larger than it.
        width, height = default
        if widest and tallest and (width > widest or height > tallest):
            width = min(width, int(widest * FIRST_SHARE))
            height = min(height, int(tallest * FIRST_SHARE))
        width, height = fit(width, height)
        return {"width": width, "height": height}
    width, height = fit(width, height)
    options: dict[str, Any] = {"width": width, "height": height}
    x, y = _number(saved.get("x")), _number(saved.get("y"))
    if x is not None and y is not None and any(
            min(x + width, sx + sw) - max(x, sx) >= MIN_VISIBLE
            and min(y + height, sy + sh) - max(y, sy) >= MIN_VISIBLE
            for sx, sy, sw, sh in shown):
        options.update(x=x, y=y)
    if saved.get("maximized") is True:
        options["maximized"] = True
    return options


def read(folder: Path) -> dict[str, Any]:
    """The geometry saved last time, or nothing."""
    try:
        data = json.loads((Path(folder) / FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class GeometryTracker:
    """Keeps the window's last reported geometry and saves it once closed."""

    def __init__(self, folder: Path, start: Mapping[str, Any], zoom: float = 1.0):
        self.folder = Path(folder)
        self.geometry: dict[str, Any] = {
            key: start[key] for key in ("width", "height", "x", "y") if key in start}
        self.geometry["maximized"] = bool(start.get("maximized"))
        self.geometry["zoom"] = float(zoom)

    def attach(self, window: Any) -> None:
        events = getattr(window, "events", None)
        if events is None:
            return
        events.resized += self.resized
        events.moved += self.moved
        events.maximized += self.maximized
        events.restored += self.restored

    def resized(self, width: int, height: int) -> None:
        # A maximised window's size is the screen's; keep the size it will
        # be restored to.
        if not self.geometry.get("maximized"):
            self.geometry.update(width=int(width), height=int(height))

    def moved(self, x: int, y: int) -> None:
        if not self.geometry.get("maximized"):
            self.geometry.update(x=int(x), y=int(y))

    def maximized(self) -> None:
        self.geometry["maximized"] = True

    def restored(self) -> None:
        self.geometry["maximized"] = False

    def zoomed(self, zoom: float) -> None:
        self.geometry["zoom"] = float(zoom)

    def save(self) -> None:
        path = self.folder / FILENAME
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            windows_safe.atomic_write_text(path, json.dumps(self.geometry, sort_keys=True))
        except OSError:
            # The window still closes; it simply opens at its default next time.
            logging.getLogger("cartovox.desktop").warning("Could not save the window's size")
