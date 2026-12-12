"""Real codecs, captured saved sources, publication guards and numerical neutrality."""
from dataclasses import replace
import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from world import animation_exports as animations
from world.jobs import GenerationCancelled, JobLaunch, JobRegistry, MemoryGate
from world.manifest import atomic_write_json
from studio_routes.jobs import dispatch_job_route
from studio_routes.library import dispatch_library_route


@pytest.fixture
def sources(tmp_path):
    from test_weather_year import build_world
    root = tmp_path / "worlds"
    world = root / "world_animated"
    world.mkdir(parents=True)
    build_world(str(world))
    with np.load(world / "world_data.npz") as data:
        arrays = {key: data[key] for key in data.files}
    realm = np.where(arrays["land"], 0, -1)
    realm[:, 65:] = np.where(arrays["land"][:, 65:], 1, -1)
    arrays["realm"] = realm
    arrays["realm_growth_km"] = np.where(arrays["land"], np.broadcast_to(np.arange(120), realm.shape) * 10., -1)
    np.savez_compressed(world / "world_data.npz", **arrays)
    # One dated conquest for the Chronicle border replay: the north passes
    # to the first realm in year 0.
    north = {"type": "area", "coordinates": [[-100, 10], [0, 10], [100, 10], [100, 80], [0, 80], [-100, 80]]}
    atomic_write_json(str(world / "historical_map.json"), {"realm_growth": {
        "enabled": True, "start_year": -40, "end_year": 40}, "eras": [
        {"id": "era_wars", "title": "Wars", "start_year": -40, "end_year": 40, "events": [
            {"id": "event_north", "title": "The north is taken", "type": "battle", "year": 0,
             "geometry": north, "state_changes": [{"action": "owner", "realm_id": "realms:realm_1"}]},
            {"id": "event_peace", "title": "Peace", "type": "treaty", "year": 30,
             "geometry": {"type": "point", "coordinates": [0, 0]}}]}]})
    atomic_write_json(str(world / "world_lore.json"), {"realms": [
        {"id": "realm_1", "name": "North", "provenance": {"realm_owner_id": 0}}]})
    history = root / ".geologic-history/history_demo"
    (history / "frames").mkdir(parents=True)
    rows = []
    for index in range(5):
        name = f"frames/era_{index}.png"
        Image.new("RGB", (120, 60), (index * 45, 100, 130)).save(history / name)
        rows.append({"age_myr": index * 10., "frame": name})
    atomic_write_json(str(history / "history.json"), {
        "kind": "geologic-cycle-history", "snapshots": rows})
    np.savez_compressed(history / "history_data.npz", elevation=np.arange(12))
    return root, world, history


def spec(sources, kind="weather-year", fmt="gif", number=1, **options):
    root, world, history = sources
    return animations.prepare(history if kind == "deep-time" else world, root / ".animations",
        "animation_" + f"{number:032x}", {"kind": kind, "format": fmt, "width": 640,
        "frames": 4, "fps": 6, **options})


# A spread is reckoned on a world with towns (tests/test_contagion.py).
@pytest.mark.parametrize("kind", [kind for kind in animations.KINDS if kind != "contagion"])
@pytest.mark.parametrize("fmt", ["gif", "webp", "mp4", "webm"])
def test_real_saved_animation_decodes_and_keeps_every_numerical_field(sources, kind, fmt):
    # A Cataclysm Lab export names its event (world/cataclysm.py).
    event = {"event": {"kind": "flood", "rise_m": 300}} if kind == "cataclysm" else {}
    current = spec(sources, kind, fmt, **event)
    archives = [sources[1] / "world_data.npz", sources[2] / "history_data.npz"]
    before = [path.read_bytes() for path in archives]
    progress = []
    result = animations.export_animation(current, progress=lambda pct, _: progress.append(pct))
    path = Path(current.output_root) / current.animation_id / f"animation.{fmt}"
    assert path.stat().st_size > 100
    assert "file=animation." + fmt in result["animation"]
    assert progress == sorted(progress) and progress[-1] == .95
    if fmt in ("gif", "webp"):
        with Image.open(path) as image:
            assert image.n_frames == 4 and image.info["loop"] == 0
            # A Chronicle frame's caption band holds a line of events too.
            assert image.size == ((640, 396) if kind == "chronicle-borders" else (640, 368))
            first = np.array(image.convert("RGB"))
            image.seek(3)
            assert not np.array_equal(first, np.array(image.convert("RGB")))
    else:
        import cv2
        capture = cv2.VideoCapture(str(path))
        assert capture.isOpened() and int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 4
        assert capture.read()[0]
        capture.release()
    assert [path.read_bytes() for path in archives] == before
    metadata = json.loads((path.parent / "animation.json").read_text())
    assert metadata["source_fingerprint"] == current.fingerprint
    assert not list(Path(current.output_root).glob(".animation-*"))


def test_an_eruption_is_filmed_on_its_vent_between_its_saved_frames(sources):
    # An eruption is drawn as the map plays it, square about the vent, at
    # as many frames as asked (world/eruption_film.py).
    event = {"kind": "eruption", "lat": 30.0, "lon": 15.0, "volume_km3": 2, "magma": "basalt"}
    current = spec(sources, "cataclysm", frames=40, event=event)
    assert current.options["film"] is True and current.frames == 40
    archive = sources[1] / "world_data.npz"
    before = archive.read_bytes()
    frames = list(animations.source_frames(current))
    assert len(frames) == 40 and {frame.size for frame in frames} == {(640, 640 + 48)}
    first, last = (np.asarray(frame)[48:] for frame in (frames[0], frames[-1]))
    assert not np.array_equal(first, last)
    # Lava glows at the vent, in the middle of the square, by the end.
    middle = last[310:330, 310:330].reshape(-1, 3).astype(int)
    assert (middle[:, 0] - middle[:, 2]).max() > 60
    assert archive.read_bytes() == before


def test_chronicle_borders_step_through_the_dated_years(sources):
    current = spec(sources, "chronicle-borders", frames=5)
    assert current.options["years"] == [0, 8, 15, 22, 30]
    frames = list(animations.source_frames(current))
    assert len(frames) == 5 and len({frame.size for frame in frames}) == 1
    # From year 0 the north is the first realm's; nothing else is recorded.
    from PIL import ImageColor
    from world.history_eras import realm_colour
    colour = np.array(ImageColor.getrgb(realm_colour(0)))
    held = np.abs(np.asarray(frames[0]).astype(int) - colour).sum(axis=-1) < 12
    # The 120 x 60 test grid is drawn at its own size, centred under the band.
    rows = np.nonzero(held)[0]
    assert rows.size > 20 and rows.max() < 76 + (320 - 60) // 2 + 30
    # The saved treaty's point is drawn on the final map itself.
    image = np.asarray(frames[-1])
    assert np.any(np.all(image[76:] == [244, 147, 112], axis=-1))


def test_chronicle_borders_need_a_dated_change(sources):
    atomic_write_json(str(sources[1] / "historical_map.json"), {})
    with pytest.raises(ValueError, match="no dated border changes"):
        spec(sources, "chronicle-borders")


def test_deep_time_samples_across_the_entire_saved_span(sources):
    current = spec(sources, "deep-time")
    assert [row["age_myr"] for row in current.options["snapshots"]] == [0, 10, 20, 40]
    current = animations.prepare(sources[2], sources[0] / ".animations", "limited",
                                 {"kind": "deep-time", "frames": 96})
    assert current.frames == 5 and current.options["saved_eras"] == 5


def test_deep_time_sample_keeps_a_skipped_events_localized_caption(sources):
    _root, _world, source = sources
    path = source / "history.json"
    history = json.loads(path.read_text())
    history["snapshots"][3]["events_since_previous_snapshot"] = {"opened_rift": 2}
    atomic_write_json(str(path), history)
    current = animations.prepare(source, sources[0] / ".animations", "captioned", {
        "kind": "deep-time", "frames": 4, "event_captions": True, "language": "fr",
    })
    assert [row["index"] for row in current.options["snapshots"]] == [0, 1, 2, 4]
    assert current.options["snapshots"][-1]["event_captions"] == ["Des rifts s’ouvrent dans la croûte continentale."]
    images = list(animations.source_frames(current))
    assert len({image.size for image in images}) == 1
    assert images[0].height == 960 // 2 + 112
    assert np.any(np.asarray(images[-1])[50:110] != [24, 32, 44])


def test_deep_time_limits_large_frame_sets_and_retains_both_ends(sources):
    _root, _world, source = sources
    path = source / "history.json"
    history = json.loads(path.read_text())
    prototype = history["snapshots"][0]
    history["snapshots"] = [{**prototype, "age_myr": index * 20} for index in range(121)]
    atomic_write_json(str(path), history)
    current = animations.prepare(source, sources[0] / ".animations", "long", {
        "kind": "deep-time", "frames": 96,
    })
    indices = [row["index"] for row in current.options["snapshots"]]
    assert len(indices) == 96 and (indices[0], indices[-1]) == (0, 120)
    assert set(np.diff(indices)) == {1, 2}


@pytest.mark.parametrize("options", [
    {"kind": "invented"}, {"format": "exe"}, {"width": 700}, {"fps": True},
    {"fps": 0}, {"frames": 97}, {"frames": 2.5}, {"layer": "unknown"}, {"ice": "no"},
])
def test_invalid_options_are_rejected_before_launch(sources, options):
    with pytest.raises(ValueError):
        animations.prepare(sources[1], sources[0] / ".animations", "invalid",
                           {"kind": "weather-year", **options})
    assert not (sources[0] / ".animations").exists()


def test_source_change_and_stop_keep_previous_exports_and_no_partial_files(sources):
    saved = spec(sources)
    animations.export_animation(saved)
    original = (Path(saved.output_root) / saved.animation_id / "animation.gif").read_bytes()
    changed = replace(saved, animation_id="animation_" + "2" * 32)
    def mutate(pct, _):
        if pct == .95:
            (sources[1] / "world_config.json").write_text('{"year_length_days": 999}')
    with pytest.raises(ValueError, match="source changed"):
        animations.export_animation(changed, progress=mutate)
    assert not (Path(saved.output_root) / changed.animation_id).exists()
    stopped = spec(sources, number=3)
    done = []
    with pytest.raises(GenerationCancelled):
        animations.export_animation(stopped, progress=lambda *_: done.append(1), stop=lambda: len(done) > 1)
    assert (Path(saved.output_root) / saved.animation_id / "animation.gif").read_bytes() == original
    assert not list(Path(saved.output_root).glob(".animation-*"))
    assert not (Path(saved.output_root) / stopped.animation_id).exists()


def test_missing_weather_and_growth_inputs_explain_the_problem(sources):
    from test_weather_year import build_world
    build_world(str(sources[1]), seasonal=False)
    with pytest.raises(LookupError, match="seasonal frames"):
        animations.export_animation(spec(sources))
    with pytest.raises(ValueError, match="realm-growth fields"):
        animations.export_animation(spec(sources, "realm-growth"))
    with pytest.raises(ValueError, match="branch is unavailable"):
        spec(sources, "realm-growth", branch="missing")


def test_history_frame_escape_is_refused(sources):
    manifest = sources[2] / "history.json"
    data = json.loads(manifest.read_text())
    data["snapshots"][0]["frame"] = "frames/../history.json"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="valid saved frame"):
        spec(sources, "deep-time")


def test_routes_launch_the_actual_job_and_download_only_published_artifacts(sources):
    import time
    registry = JobRegistry()
    context = {"worlds_root": lambda: str(sources[0]), "launch": registry.launch}
    response = dispatch_job_route('/api/animations', worlds_root=str(sources[0]),
        body={"kind": "weather-year", "world_id": "world_animated", "width": 640, "frames": 4}, context=context)
    assert response.status == 200
    job_id = response.body["world_id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and registry.status_snapshot(job_id, "", 0)["status"] in ("running", "queued"):
        time.sleep(.01)
    job = registry.status_snapshot(job_id, "", 0)
    assert job["status"] == "completed", job
    download = dispatch_library_route('GET', '/api/animations/download', worlds_root=str(sources[0]),
        query={"id": [job_id], "file": ["animation.gif"]}, context=context)
    assert download.content_type == "image/gif" and Path(download.path).is_file()
    assert download.download_name == "weather-year.gif"
    named = dispatch_library_route('GET', '/api/animations/download', worlds_root=str(sources[0]),
        query={"id": [job_id], "file": ["animation.gif"], "name": ["Żurawie.gif"]}, context=context)
    assert named.download_name == "Żurawie.gif" and named.path == download.path
    bad = dispatch_library_route('GET', '/api/animations/download', worlds_root=str(sources[0]),
        query={"id": ["../world_animated"], "file": ["world_data.npz"]}, context=context)
    assert bad.status == 400


@pytest.mark.parametrize('action', ['cancel', 'change'])
def test_queued_export_can_stop_or_reject_later_source_edits(sources, action):
    import threading
    import time
    done = threading.Event()
    registry = JobRegistry(gate=MemoryGate())
    def hold(handle):
        done.wait(5)
        handle.complete('Done')
    registry.launch(JobLaunch('world_holder', None, '', 'holding', 'holding', hold))
    context = {'worlds_root': lambda: str(sources[0]), 'launch': registry.launch}
    try:
        response = dispatch_job_route('/api/animations', worlds_root=str(sources[0]),
            body={'kind': 'weather-year', 'world_id': 'world_animated', 'width': 640, 'frames': 4}, context=context)
        job_id = response.body['world_id']
        assert registry.status_snapshot(job_id, '', 0)['status'] == 'queued'
        if action == 'cancel':
            _, status = registry.request_cancel(job_id)
            assert status == 200 and registry.status_snapshot(job_id, '', 0)['status'] == 'cancelled'
        else:
            (sources[1] / 'world_config.json').write_text('{"year_length_days":999}')
            done.set()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and registry.status_snapshot(job_id, '', 0)['status'] in ('queued', 'running'):
                time.sleep(.01)
            job = registry.status_snapshot(job_id, '', 0)
            assert job['status'] == 'failed' and 'source changed' in job['error']
        assert not (sources[0] / '.animations').exists()
    finally:
        done.set()


def test_encoder_unavailable_cleans_partial_output_and_explains_gif(sources, monkeypatch):
    import cv2
    class Unavailable:
        def isOpened(self):
            return False
        def release(self):
            pass
    monkeypatch.setattr(cv2, 'VideoWriter', lambda *_: Unavailable())
    current = spec(sources, fmt='mp4')
    with pytest.raises(ValueError, match='Choose GIF'):
        animations.export_animation(current)
    assert not list(Path(current.output_root).iterdir())


def test_download_refuses_an_output_folder_symlink_outside_library(sources, tmp_path):
    external = tmp_path / 'external'
    external.mkdir()
    (sources[0] / '.animations').symlink_to(external, target_is_directory=True)
    response = dispatch_library_route('GET', '/api/animations/download', worlds_root=str(sources[0]),
        query={'id': ['animation_' + '1' * 32], 'file': ['animation.gif']},
        context={'worlds_root': lambda: str(sources[0])})
    assert response.status == 404
