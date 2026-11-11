"""The desktop window reopens as it was left, within the screens there are."""
import json
from types import SimpleNamespace

from desktop import window_geometry as geometry

DEFAULT = (1440, 900)
MINIMUM = (960, 640)
LAPTOP = SimpleNamespace(x=0, y=0, width=1366, height=768)
DESK = SimpleNamespace(x=0, y=0, width=2560, height=1440)


def options(saved, screens):
    return geometry.window_options(saved, screens, default=DEFAULT, minimum=MINIMUM)


def test_a_first_window_fits_a_screen_smaller_than_its_default():
    assert options({}, [LAPTOP]) == {"width": 1256, "height": 706}
    assert options({}, [DESK]) == {"width": 1440, "height": 900}
    # No screen could be read: the default, as before.
    assert options({}, []) == {"width": 1440, "height": 900}


def test_a_saved_window_opens_where_and_as_large_as_it_was_left():
    saved = {"width": 1800, "height": 1100, "x": 200, "y": 120, "maximized": False}
    assert options(saved, [DESK]) == {"width": 1800, "height": 1100, "x": 200, "y": 120}
    assert options(dict(saved, maximized=True), [DESK])["maximized"] is True


def test_a_window_saved_off_every_screen_opens_without_its_old_place():
    # It was on a second monitor that has since been unplugged.
    saved = {"width": 1200, "height": 800, "x": 2700, "y": 100}
    assert options(saved, [DESK]) == {"width": 1200, "height": 800}


def test_a_saved_size_is_kept_inside_the_screen_and_above_the_minimum():
    assert options({"width": 3000, "height": 2000, "x": 0, "y": 0}, [LAPTOP]) == {
        "width": 1366, "height": 768, "x": 0, "y": 0}
    # Smaller than the window may be, or not a number: the default instead.
    assert options({"width": 500, "height": 300}, [DESK]) == {"width": 1440, "height": 900}
    assert options({"width": "wide", "height": True}, [DESK]) == {"width": 1440, "height": 900}


class Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def set(self, *args):
        for handler in self.handlers:
            handler(*args)


def test_the_tracker_saves_what_the_window_reported_once_closed(tmp_path):
    events = SimpleNamespace(resized=Event(), moved=Event(), maximized=Event(), restored=Event())
    tracker = geometry.GeometryTracker(tmp_path, {"width": 1440, "height": 900})
    tracker.attach(SimpleNamespace(events=events))
    events.resized.set(1600, 1000)
    events.moved.set(40, 60)
    events.maximized.set()
    # The maximised size is the screen's; the size to restore to is kept.
    events.resized.set(2560, 1440)
    tracker.save()
    saved = json.loads((tmp_path / geometry.FILENAME).read_text())
    assert saved == {"width": 1600, "height": 1000, "x": 40, "y": 60, "maximized": True, "zoom": 1.0}
    assert geometry.read(tmp_path) == saved
    events.restored.set()
    tracker.save()
    assert geometry.read(tmp_path)["maximized"] is False


def test_an_unreadable_file_is_no_saved_geometry(tmp_path):
    (tmp_path / geometry.FILENAME).write_text("{not json")
    assert geometry.read(tmp_path) == {}
    assert geometry.read(tmp_path / "missing") == {}
