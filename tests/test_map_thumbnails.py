"""Small pictures of a world's own maps (studio_routes/map_thumbnails.py).

The Map layers drawer and the command palette show each map as a 160x80
picture of this world: drawn once, kept under previews/maps/ by the revision
of what it was drawn from, and replaced when that changes.
"""
from __future__ import annotations

import io
import os
import time

from PIL import Image

from studio_routes import map_thumbnails
from studio_routes.parsers import FileResponse, JsonResponse
from world.map_catalog import PLAIN_LINES, STATIC_MAP_VIEWS, plain_line


def _png(path, colour, size=(720, 360)):
    Image.new("RGB", size, colour).save(path)


def test_a_saved_sheet_is_shrunk_once_and_kept(tmp_path):
    _png(tmp_path / "01_relief.png", (40, 120, 60))
    answer = map_thumbnails.get_map_thumbnail("w", str(tmp_path), {"file": ["01_relief.png"],
                                                                   "rev": ["abc"]}, {})
    assert isinstance(answer, FileResponse)
    assert answer.content_type == "image/jpeg"
    assert "immutable" in answer.cache_control
    with Image.open(answer.path) as picture:
        assert picture.size == map_thumbnails.THUMB_SIZE
    kept = os.path.getmtime(answer.path)
    again = map_thumbnails.get_map_thumbnail("w", str(tmp_path), {"file": ["01_relief.png"]}, {})
    assert again.path == answer.path and os.path.getmtime(again.path) == kept
    assert again.cache_control == "private, no-cache"


def test_the_saved_opening_picture_and_drawer_thumbnail_keep_separate_sizes(tmp_path):
    source = tmp_path / "01_relief.png"
    _png(source, (40, 120, 60))
    query = {"file": [source.name]}
    picture = map_thumbnails.get_map_thumbnail("w", str(tmp_path),
                                             {**query, "opening": ["1"]}, {})
    drawer = map_thumbnails.get_map_thumbnail("w", str(tmp_path), query, {})
    with Image.open(picture.path) as opening_image, Image.open(drawer.path) as drawer_image:
        assert opening_image.size == (640, 320)
        assert drawer_image.size == (160, 80)


def test_a_changed_sheet_makes_a_new_picture_and_drops_the_old(tmp_path):
    source = tmp_path / "01_relief.png"
    _png(source, (40, 120, 60))
    first = map_thumbnails.get_map_thumbnail("w", str(tmp_path), {"file": ["01_relief.png"]}, {})
    time.sleep(0.01)
    _png(source, (200, 20, 20), size=(700, 350))
    second = map_thumbnails.get_map_thumbnail("w", str(tmp_path), {"file": ["01_relief.png"]}, {})
    assert second.path != first.path
    assert not os.path.exists(first.path)
    assert os.listdir(tmp_path / "previews" / "maps") == [os.path.basename(second.path)]


def test_a_saved_field_view_is_drawn_through_the_dynamic_renderer(tmp_path, monkeypatch):
    from world import dynamic_maps, render_cache

    drawn = []

    def render(world_dir, view):
        drawn.append(view)
        buffer = io.BytesIO()
        Image.new("RGB", (360, 180), (10, 20, 200)).save(buffer, "PNG")
        return buffer.getvalue()

    monkeypatch.setattr(dynamic_maps, "render_dynamic_map", render)
    monkeypatch.setattr(render_cache, "view_revision", lambda world_dir, view: "r1")
    view = sorted(dynamic_maps.DYNAMIC_VIEW_IDS)[0]
    answer = map_thumbnails.get_map_thumbnail("w", str(tmp_path), {"view": [view]}, {})
    assert isinstance(answer, FileResponse)
    assert os.path.basename(answer.path) == f"view-{view}-r1.jpg"
    map_thumbnails.get_map_thumbnail("w", str(tmp_path), {"view": [view]}, {})
    assert drawn == [view]


def test_bad_requests_are_refused(tmp_path):
    cases = [{}, {"view": ["relief"], "file": ["a.png"]}, {"file": ["../x.png"]},
             {"file": [".hidden.png"]}, {"file": ["world.json"]}, {"view": ["no_such_view"]},
             {"file": ["missing.png"]}]
    for query in cases:
        answer = map_thumbnails.get_map_thumbnail("w", str(tmp_path), query, {})
        assert isinstance(answer, JsonResponse) and answer.status in (400, 404), query


def test_every_view_has_a_plain_line():
    """A view's line is its shortlist line, its own plain line, or the first
    sentence of its description; never empty for a view the app defines."""
    for view in STATIC_MAP_VIEWS:
        line = plain_line(view, {view_id: line for view_id, line in
                                 ((v["id"], next(iter((v.get("tasks") or {}).values()), ""))
                                  for v in STATIC_MAP_VIEWS) if line})
        assert line and len(line) <= 90, (view["id"], line)
    assert plain_line({"id": "x", "description": "First part. Second part."}, {}) == "First part"
    assert all(len(line) <= 64 for line in PLAIN_LINES.values())
