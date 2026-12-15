"""Export › Animation for a city (TT-7, world/animation_exports.py kind "town"): the
size, rate and length are checked before a frame is drawn, a GIF is kept to 1080p and
slower rates, the frames are encoded as they arrive, and the route takes a city with no
saved world."""
import json
import threading
from dataclasses import replace

import pytest

from test_globe_turntable import frame
from world import animation_exports as animations
from world.jobs import JobRegistry
from studio_routes.jobs import dispatch_job_route


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "worlds"
    root.mkdir(parents=True)
    return root


def _prepare(library, number, **body):
    return animations.prepare(library, library / ".animations", "animation_" + str(number) * 32,
                              {"kind": "town", **body})


def test_a_town_clip_is_its_length_at_its_rate_and_size(library):
    spec = _prepare(library, 1, format="mp4", size="1080p", fps=30, seconds=10)
    assert (spec.kind, spec.width, spec.options["height"], spec.frames, spec.fps) == ("town", 1920, 1080, 300, 30)
    spec = _prepare(library, 2, format="gif", size="720p", fps=12, seconds=4)
    assert (spec.width, spec.frames) == (1280, 48)
    assert _prepare(library, 3, format="webm", size="4k", fps=24, seconds=2).width == 3840
    for bad in ({"format": "webp"}, {"size": "square"}, {"fps": 25}, {"seconds": 1}, {"seconds": 61},
                {"format": "gif", "size": "4k", "fps": 12}, {"format": "gif", "fps": 30},
                {"format": "mp4", "fps": 12}, {"title": "x" * 121}):
        with pytest.raises(ValueError):
            _prepare(library, 4, **{"format": "mp4", "size": "1080p", "fps": 30, "seconds": 4, **bad})


@pytest.mark.parametrize("fmt", ["webm", "gif"])
def test_the_town_s_frames_are_encoded_as_they_arrive(library, fmt):
    spec = _prepare(library, 5, format=fmt, size="720p", fps=24 if fmt == "webm" else 10, seconds=2)
    spec = replace(spec, width=48, frames=6, options={**spec.options, "height": 32})
    animations.open_frames(spec)
    try:
        sender = threading.Thread(target=lambda: [animations.offer_frame(spec.animation_id, i, frame(i))
                                                  for i in range(spec.frames)])
        sender.start()
        result = animations.export_animation(spec)
        sender.join()
    finally:
        animations.close_frames(spec.animation_id)
    folder = library / ".animations" / spec.animation_id
    assert result["frames"] == 6 and result["animation"].endswith(f"file=animation.{fmt}")
    assert result["bytes"] == (folder / f"animation.{fmt}").stat().st_size > 0
    info = json.loads((folder / "animation.json").read_text())
    assert info["kind"] == "town" and info["frames"] == 6


def test_the_route_takes_a_city_with_no_saved_world(library):
    registry = JobRegistry()
    context = {"worlds_root": lambda: str(library), "launch": registry.launch}
    response = dispatch_job_route("/api/animations", worlds_root=str(library), body={
        "kind": "town", "format": "mp4", "size": "720p", "fps": 24, "seconds": 2, "title": "Saltmere"},
        context=context)
    assert response.status in (200, 202), response.body
    assert response.body["frames"] == 48 and response.body["width"] == 1280 and response.body["height"] == 720
    registry.request_cancel(response.body["world_id"])


def test_a_first_city_on_a_fresh_install_exports_with_no_library_folder_yet(tmp_path):
    # The worlds folder is made with the first world; a city planned before
    # that was refused ("Open the city again") because the folder was missing.
    root = tmp_path / "worlds"
    registry = JobRegistry()
    context = {"worlds_root": lambda: str(root), "launch": registry.launch}
    response = dispatch_job_route("/api/animations", worlds_root=str(root), body={
        "kind": "town", "format": "webm", "size": "720p", "fps": 24, "seconds": 2}, context=context)
    assert response.status in (200, 202), response.body
    registry.request_cancel(response.body["world_id"])
