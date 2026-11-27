"""Export › Spinning globe: a seamless turn, frames handed to the encoder one
at a time for every format, and a stop that publishes nothing."""
import base64
from dataclasses import replace
from io import BytesIO
import json
import math
import threading
import time

from PIL import Image
import pytest

from node_helpers import WEB, run_commonjs
from world import animation_exports as animations
from world.jobs import GenerationCancelled, JobRegistry
from world.manifest import atomic_write_json
from studio_routes.jobs import dispatch_job_route
from studio_routes.registry import dispatch_exact_route


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "worlds"
    world = root / "world_turning"
    world.mkdir(parents=True)
    atomic_write_json(str(world / "world_config.json"), {"axial_tilt_deg": 31.5})
    return root, world


def turntable(library, fmt="gif", background="space", number=1, frames=5, **options):
    root, world = library
    spec = animations.prepare(world, root / ".animations", f"animation_{number:032x}", {
        "kind": "turntable", "format": fmt, "size": "720p", "fps": 24, "seconds": 4,
        "background": background, **options})
    # A tiny frame keeps the codecs quick; the sizes themselves are checked below.
    return replace(spec, width=48, frames=frames, options={**spec.options, "height": 32})


def frame(index, clear=False, size=(48, 32)):
    """A frame whose left edge carries its number, so order can be read back."""
    picture = Image.new("RGBA" if clear else "RGB", size, (20, 30, 60, 255) if clear else (20, 30, 60))
    for y in range(size[1]):
        picture.putpixel((index * 6 % size[0], y), (250, 240, 200, 255) if clear else (250, 240, 200))
    if clear:
        for x in range(size[0]):
            picture.putpixel((x, 0), (0, 0, 0, 0))
    buffer = BytesIO()
    picture.save(buffer, "PNG" if clear else "JPEG", quality=95)
    return base64.b64encode(buffer.getvalue()).decode()


def feed(spec, clear=False):
    def send():
        for index in range(spec.frames):
            animations.offer_frame(spec.animation_id, index, frame(index, clear))
    thread = threading.Thread(target=send)
    thread.start()
    return thread


@pytest.mark.parametrize("fmt,background", [
    ("gif", "space"), ("gif", "transparent"), ("webp", "space"), ("webp", "transparent"),
    ("mp4", "space"), ("webm", "space")])
def test_every_format_takes_the_frames_as_they_arrive(library, fmt, background):
    spec = turntable(library, fmt, background)
    animations.open_frames(spec)
    try:
        sender = feed(spec, background == "transparent")
        result = animations.export_animation(spec)
        sender.join()
    finally:
        animations.close_frames(spec.animation_id)
    assert result["frames"] == spec.frames
    folder = library[0] / ".animations" / spec.animation_id
    info = json.loads((folder / "animation.json").read_text())
    assert info["kind"] == "turntable" and info["options"]["background"] == background
    if fmt in ("gif", "webp"):
        with Image.open(folder / f"animation.{fmt}") as saved:
            assert saved.n_frames == spec.frames and saved.info.get("loop") == 0
            # The frames keep their order: frame i's bright column is at 6 i.
            for index in range(spec.frames):
                saved.seek(index)
                rgba = saved.convert("RGBA")
                assert rgba.getpixel((index * 6, 16))[0] > 200
                if background == "transparent":
                    assert rgba.getpixel((10, 0))[3] == 0
                    assert rgba.getpixel((10, 16))[3] == 255


def test_the_queue_holds_only_a_few_frames(library):
    spec = turntable(library, frames=12)
    queue = animations.open_frames(spec)
    try:
        with pytest.raises(ValueError, match="in order"):
            animations.offer_frame(spec.animation_id, 1, frame(1))
        for index in range(animations.FRAME_QUEUE):
            animations.offer_frame(spec.animation_id, index, frame(index))
        stuck = threading.Thread(target=animations.offer_frame,
                                 args=(spec.animation_id, animations.FRAME_QUEUE, frame(0)))
        stuck.start()
        time.sleep(.3)
        # The page waits for room rather than piling frames up.
        assert stuck.is_alive() and queue.waiting.qsize() == animations.FRAME_QUEUE
        with pytest.raises(ValueError, match="one frame at a time"):
            animations.offer_frame(spec.animation_id, 0, frame(0))
    finally:
        animations.close_frames(spec.animation_id)
    stuck.join(2)
    assert not stuck.is_alive()


def test_stop_publishes_nothing_and_refuses_later_frames(library):
    spec = turntable(library, frames=8)
    animations.open_frames(spec)
    sent = []

    def send():
        for index in range(3):
            animations.offer_frame(spec.animation_id, index, frame(index))
            sent.append(index)

    thread = threading.Thread(target=send)
    thread.start()
    thread.join()
    taken = []
    # Stopped after two frames are encoded, with more still waiting.
    with pytest.raises(GenerationCancelled):
        animations.export_animation(spec, progress=lambda *_: taken.append(1), stop=lambda: len(taken) >= 2)
    animations.close_frames(spec.animation_id)
    with pytest.raises(LookupError):
        animations.offer_frame(spec.animation_id, 3, frame(3))
    output = library[0] / ".animations"
    assert not (output / spec.animation_id).exists() and not list(output.glob(".animation-*"))


def test_a_wrong_sized_frame_fails_the_export(library):
    spec = turntable(library, frames=3)
    animations.open_frames(spec)
    try:
        animations.offer_frame(spec.animation_id, 0, frame(0, size=(64, 32)))
        with pytest.raises(ValueError, match="wrong size"):
            animations.export_animation(spec)
    finally:
        animations.close_frames(spec.animation_id)


@pytest.mark.parametrize("options,message", [
    ({"size": "4k", "format": "gif"}, "4K"), ({"background": "transparent", "format": "mp4"}, "clear sky"),
    ({"fps": 25}, "24 or 30"), ({"seconds": 3}, "Length"), ({"seconds": 21}, "Length"),
    ({"tilt": "yes"}, "on or off"), ({"size": "8k"}, "Choose 720p"), ({"direction": "up"}, "eastward"),
])
def test_choices_that_do_not_go_together_are_refused(library, options, message):
    root, world = library
    with pytest.raises(ValueError, match=message):
        animations.prepare(world, root / ".animations", "animation_" + "0" * 32,
                           {"kind": "turntable", "format": "mp4", **options})


def test_sizes_and_frame_count(library):
    root, world = library
    spec = animations.prepare(world, root / ".animations", "animation_" + "0" * 32, {
        "kind": "turntable", "format": "mp4", "size": "4k", "fps": 30, "seconds": 20})
    assert (spec.width, spec.options["height"], spec.frames) == (3840, 2160, 600)
    assert animations.axial_tilt(str(world)) == 31.5


def test_routes_launch_the_job_and_take_frames(library):
    root, _world = library
    registry = JobRegistry()
    context = {"worlds_root": lambda: str(root), "launch": registry.launch}
    response = dispatch_job_route("/api/animations", worlds_root=str(root), body={
        "kind": "turntable", "world_id": "world_turning", "format": "gif", "size": "720p",
        "fps": 24, "seconds": 4}, context=context)
    assert response.status == 200, response.body
    job = response.body["world_id"]
    assert response.body["frames"] == 96 and response.body["axial_tilt_deg"] == 31.5
    bad = dispatch_exact_route("POST", "/api/animations/frame", body={"id": job, "index": 5, "image": frame(0)})
    assert bad.status == 400
    assert dispatch_exact_route("POST", "/api/animations/frame", body={
        "id": "animation_" + "f" * 32, "index": 0, "image": frame(0)}).status == 410
    cancel = registry.request_cancel(job)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and registry.status_snapshot(job, "", 0)["status"] == "running":
        time.sleep(.02)
    assert registry.status_snapshot(job, "", 0)["status"] == "cancelled", cancel
    assert dispatch_exact_route("POST", "/api/animations/frame", body={
        "id": job, "index": 0, "image": frame(0)}).status == 410


def test_the_loop_is_seamless_and_the_panel_sends_every_frame_once():
    result = run_commonjs(WEB / "globe-turntable.js", r'''
      const frames = api.frameCount(4, 24);
      const step = api.angle(1, frames, 1);
      const steps = Array.from({length: frames}, (_, i) => api.angle(i + 1, frames, 1) - api.angle(i, frames, 1));
      const seam = api.angle(frames, frames, 1) - 2 * Math.PI;
      const west = api.angle(frames, frames, -1) + 2 * Math.PI;
      // The panel against a fake globe and server: what it asks the globe to draw and sends.
      const turns = [], sent = [];
      let finished = 0, status = 'queued';
      const doc = {createElement: () => {
        const nodes = {};
        const node = {hidden: false, value: '', checked: false, disabled: false, style: {}, textContent: '',
          setAttribute() {}, addEventListener() {}, focus() {},
          querySelector(selector) {
            if (!nodes[selector]) nodes[selector] = {hidden: false, disabled: false, textContent: '', value: '',
              checked: selector.includes('tilt') || selector.includes('clouds'),
              querySelector: () => ({disabled: false})};
            return nodes[selector];
          }, querySelectorAll: () => []};
        node.nodes = nodes;
        return node;
      }};
      const host = {appendChild() {}};
      const win = {setTimeout: (fn) => { status = 'running'; fn(); }, FileReader: class {
        readAsDataURL(blob) { this.result = 'data:image/jpeg;base64,' + blob; this.onload(); } }};
      const globe = {sky: {realistic: true}, async turntable(options) {
        return {frame: async (turn) => { turns.push(turn); return 'QUJD'; }, finish: () => { finished += 1; }};
      }};
      const reply = (body, ok = true, code = 200) => ({ok, status: code, json: async () => body});
      const request = async (url, init) => {
        if (url === '/api/animations') return reply({world_id: 'animation_' + 'a'.repeat(32), frames: 96, axial_tilt_deg: 24});
        if (url === '/api/animations/frame') { sent.push(JSON.parse(init.body).index); return reply({}); }
        if (url.startsWith('/api/generate/status')) {
          return reply(sent.length === 96 ? {status: 'completed', outputs: {frames: 96, codec: 'gif',
            animation: '/api/animations/download?id=animation_' + 'a'.repeat(32) + '&file=animation.gif'}} : {status});
        }
        return reply({});
      };
      const panel = api.createPanel({doc, win, host, globe: () => globe, worldId: () => 'world_x', worldName: () => 'Łąka', request});
      const element = panel.open();
      element.nodes['[data-turntable="seconds"]'].value = '4';
      element.nodes['[data-turntable="fps"]'].value = '24';
      element.nodes['[data-turntable="format"]'].value = 'gif';
      element.nodes['[data-turntable="size"]'].value = '720p';
      const outputs = await panel.start();
      return {frames, step, spread: Math.max(...steps) - Math.min(...steps), seam, west,
              turns: turns.length, first: turns[0], last: turns[turns.length - 1], sent, finished,
              download: element.nodes['[data-turntable-download]'].href,
              outputs, choice: api.normalise({format: 'mp4', background: 'transparent', size: '4k'}),
              gif4k: api.normalise({format: 'gif', size: '4k'}).size};
    ''')
    assert result["frames"] == 96
    assert result["spread"] < 1e-12
    assert abs(result["seam"]) < 1e-12 and abs(result["west"]) < 1e-12
    assert result["turns"] == 96 and result["first"] == 0
    assert math.isclose(result["last"] + result["step"], 2 * math.pi)
    assert result["sent"] == list(range(96))
    assert result["finished"] >= 1 and result["outputs"]["frames"] == 96
    assert result["download"].endswith("&name=%C5%81%C4%85ka-spinning-globe.gif")
    assert result["choice"]["background"] == "space" and result["choice"]["size"] == "4k"
    assert result["gif4k"] == "1080p"
