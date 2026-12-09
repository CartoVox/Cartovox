"""Very large maps (docs/region-worlds.md, phase R6; world/large_maps.py):
the banded PNG, tiles that agree across their seams, memory bounded by a
band, names that stay clear of each other at the export's scale, and the
export as a job whose file downloads with its extension."""

import io
import itertools
import math
import json
import os
import time
import tracemalloc
import xml.etree.ElementTree as ET
import zlib

import numpy as np
import pytest
from PIL import Image

from world import continent_generation as gen
from world import continent_gazetteer as gz
from world import continent_tiles as ct
from world import continent_views as cv
from world import continents as cn
from world import large_map_draw as draw
from world import large_map_writers as writers
from world import large_maps as lm

from test_continent_labels import _hashes, _saved_world


@pytest.fixture(scope="module")
def continent(tmp_path_factory):
    """A generated continent with names, on 48-cell tiles."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cn, "TILE_CELLS", 48)
        patch.setattr(ct, "TILE_CELLS", 48)
        cn._ANALYSES.clear()
        gz._CACHE.clear()
        cv._ARRAYS.clear()
        root = tmp_path_factory.mktemp("large-maps")
        world = _saved_world(root)
        gen.generate(str(world), 1, workers=1)
        yield world
        cn._ANALYSES.clear()
        gz._CACHE.clear()
        cv._ARRAYS.clear()


def _request(**choices):
    body = {"subject": {"kind": "continent", "number": 1}, "size": 1024, "format": "png",
            "view": "relief", "layers": []}
    body.update(choices)
    return lm.clean_request(body)


def _read_png(data):
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))


# ---------------------------------------------------------------------------
# The writers
# ---------------------------------------------------------------------------

def test_the_banded_png_reads_back_as_the_picture_it_was_given():
    rng = np.random.default_rng(3)
    picture = rng.integers(0, 256, size=(203, 157, 3), dtype=np.uint8)
    # Smooth runs too, so every Paeth predictor is exercised.
    picture[:60] = np.linspace(0, 255, 157, dtype=np.uint8)[None, :, None]
    buffer = io.BytesIO()
    png = writers.BandedPNG(buffer, 157, 203, text={"Title": "Ostmark"})
    for start, rows in ((0, 64), (64, 1), (65, 100), (165, 38)):
        png.write(picture[start:start + rows])
    png.close()
    image = Image.open(io.BytesIO(buffer.getvalue()))
    assert image.size == (157, 203) and image.mode == "RGB"
    assert round(image.info["dpi"][0]) == writers.PRINT_DPI
    assert np.array_equal(np.asarray(image), picture)
    with pytest.raises(ValueError):
        writers.BandedPNG(io.BytesIO(), 4, 4).write(np.zeros((5, 4, 3), dtype=np.uint8))
    short = writers.BandedPNG(io.BytesIO(), 4, 4)
    short.write(np.zeros((2, 4, 3), dtype=np.uint8))
    with pytest.raises(ValueError):
        short.close()


def test_symbol_paths_parse_with_their_arcs():
    vertices, codes = draw.parse_symbol_path("M-0.5 0a0.5 0.5 0 1 0 1 0a0.5 0.5 0 1 0 -1 0Z")
    # A circle of radius one half round the origin.
    radius = np.hypot(vertices[:, 0], vertices[:, 1])
    assert np.allclose(radius[codes != 4][:-1], 0.5) and 4 in codes
    assert (np.abs(vertices) <= 0.5 + 0.03).all()


# ---------------------------------------------------------------------------
# Tiles and seams
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("view", ["relief", "koppen", "temperature"])
def test_neighbouring_tiles_agree_on_every_pixel_they_share(continent, view):
    subject = lm.subject_for(str(continent), {"kind": "continent", "number": 1})
    layout = lm.Layout(subject.frame, 2048, 1.0)
    left = lm.raster_block(subject, layout, view, None, 300, 200, 400, 300)
    right = lm.raster_block(subject, layout, view, None, 600, 200, 400, 300)
    below = lm.raster_block(subject, layout, view, None, 300, 420, 400, 300)
    assert np.array_equal(left[:, 300:], right[:, :100])
    assert np.array_equal(left[220:], below[:80])
    # Deep zoom: a fine cell many pixels across, class edges drawn smooth.
    deep = lm.Layout(subject.frame, 16384, 1.0)
    a = lm.raster_block(subject, deep, view, None, 5000, 4000, 300, 300)
    b = lm.raster_block(subject, deep, view, None, 5100, 4100, 300, 300)
    assert np.array_equal(a[100:, 100:], b[:200, :200])


def test_a_banded_export_is_the_picture_drawn_whole(continent, tmp_path, monkeypatch):
    monkeypatch.setattr(lm, "TILE_PX", 96)
    monkeypatch.setattr(lm, "CHUNK_PX", 192)
    request = _request(size=1100)
    target = str(tmp_path / "map.png")
    result = lm.export(str(continent), request, target)
    assert result["bands"] > 5 and result["tiles"] > 30
    with open(target, "rb") as handle:
        drawn = _read_png(handle.read())
    subject = lm.subject_for(str(continent), request["subject"])
    layout = lm.Layout(subject.frame, 1100, 1.0)
    whole = lm.raster_block(subject, layout, "relief", None, 0, 0, layout.width, layout.height)
    assert drawn.shape == whole.shape == (layout.height, layout.width, 3)
    assert max(layout.width, layout.height) == 1100
    assert np.array_equal(drawn, whole)


def test_memory_is_bounded_by_a_band(continent, tmp_path, monkeypatch):
    monkeypatch.setattr(lm, "TILE_PX", 64)
    monkeypatch.setattr(lm, "CHUNK_PX", 128)
    request = _request(size=4096, layers=list(lm.DEFAULT_LAYERS))
    target = str(tmp_path / "map.png")
    largest = []
    write = writers.BandedPNG.write

    def watched(self, band):
        largest.append(band.nbytes)
        return write(self, band)

    held = []

    def progress(_fraction, label):
        # The scene (names, symbols, coast) is the continent's, whatever the
        # picture's size: measure what the bands add, from the first drawn.
        if label.startswith("Drawing band 1 of"):
            tracemalloc.reset_peak()
            held.append(tracemalloc.get_traced_memory()[0])

    monkeypatch.setattr(writers.BandedPNG, "write", watched)
    tracemalloc.start()
    try:
        result = lm.export(str(continent), request, target, progress=progress)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    peak -= held[0]
    picture = result["width"] * result["height"] * 3
    band = result["width"] * 64 * 3
    assert result["bands"] > 30 and max(largest) == band
    # A few bands' worth (the band, its drawing layer, the mixing's working
    # rows), never the picture's.
    assert peak < 16 * band and peak < picture / 4, (peak, band, picture)


# ---------------------------------------------------------------------------
# Names and symbols at the export's scale
# ---------------------------------------------------------------------------

def test_a_continent_export_writes_summit_heights_when_asked(continent):
    subject = lm.subject_for(str(continent), {"kind": "continent", "number": 1})
    plain = [row["text"] for row in subject.labels()["placed"]["labels"] if row["kind"] == "peak"]
    subject.peak_heights = "metric"
    tall = [row["text"] for row in subject.labels()["placed"]["labels"] if row["kind"] == "peak"]
    if not plain:
        pytest.skip("the fixture continent names no summit")
    assert all(text.endswith(" m") for text in tall)
    assert {text.rsplit(" ", 2)[0] for text in tall} <= set(plain)


@pytest.mark.parametrize("long_px,text_scale", [(2048, 1.0), (4096, 1.0), (4096, 2.0), (3000, 1.5)])
def test_names_are_clear_of_each_other_at_the_export_scale(continent, long_px, text_scale):
    subject = lm.subject_for(str(continent), {"kind": "continent", "number": 1})
    layout = lm.Layout(subject.frame, long_px, text_scale)
    placed = subject.labels()
    _shapes, _texts, keep_out = lm.furniture(layout, subject, subject.name, "Physical relief",
                                             world="World")
    names, zoom = lm.export_labels(placed["placed"], placed["shape"], layout, keep_out=keep_out)
    assert names and zoom in range(placed["placed"]["zooms"][0], placed["placed"]["zooms"][1] + 1)
    _zoom, ratio = layout.label_zoom(placed["placed"]["zooms"])
    # Set near the size asked for: within a factor of the square root of two.
    if placed["placed"]["zooms"][0] < zoom < placed["placed"]["zooms"][1]:
        assert text_scale / 2 ** 0.5 <= ratio <= text_scale * 2 ** 0.5
    for a, b in itertools.combinations(names, 2):
        for box_a in a["boxes"]:
            for box_b in b["boxes"]:
                assert not lm._overlaps(box_a, box_b, pad=0.0), (a["text"], b["text"])
    for name in names:
        for box in name["boxes"]:
            assert 0 <= box[0] and 0 <= box[1] and box[2] <= layout.width and box[3] <= layout.height
            assert not any(lm._overlaps(box, k, pad=0.0) for k in keep_out)
    # Each glyph is drawn inside its slot: narrowed where its face is wider.
    _marks, letters = lm._lettering_items(names, ratio, False)
    for letter in letters:
        for (ch, x, _y, _angle, slot), (vertices, _codes, transform) in zip(
                [g for g in letter.glyphs if g[0].strip()], draw._glyph_transforms(letter)):
            drawn = transform.transform(vertices)
            if abs(_angle) < 1e-6:
                assert drawn[:, 0].min() >= x - slot / 2 - 0.02 * letter.size, ch
                assert drawn[:, 0].max() <= x + slot / 2 + 0.02 * letter.size, ch


def test_symbols_are_placed_for_the_export_and_drawn_as_vectors(continent, tmp_path):
    request = _request(size=2048, format="svg", layers=["symbols", "labels", "places", "coast"])
    target = str(tmp_path / "map.svg")
    result = lm.export(str(continent), request, target)
    assert result["counts"]["symbols"] > 0 and result["counts"]["names"] > 0
    root = ET.parse(target).getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    tiles = root.findall("s:g[@id='raster-tiles']/s:image", ns)
    assert len(tiles) == result["tiles"]
    uses = root.findall(".//s:g[@id='symbols']/s:use", ns)
    assert len(uses) == result["counts"]["symbols"]
    defined = {g.get("id") for g in root.findall("s:defs/s:g", ns)}
    href = "{http://www.w3.org/1999/xlink}href"
    assert {use.get(href)[1:] for use in uses} <= defined
    assert root.findall(".//s:g[@id='names']/s:text", ns) or root.findall(".//s:g[@id='names']/s:g", ns)
    assert root.findall(".//s:g[@id='coast']/s:path", ns)


def test_the_pdf_is_one_page_of_tiles_with_vectors_over_them(continent, tmp_path):
    from pypdf import PdfReader
    request = _request(size=1500, format="pdf", layers=list(lm.LAYERS))
    target = str(tmp_path / "map.pdf")
    result = lm.export(str(continent), request, target)
    reader = PdfReader(target)
    assert len(reader.pages) == 1
    page = reader.pages[0]
    xobjects = page["/Resources"]["/XObject"]
    images = [key for key in xobjects if key.startswith("/Im")]
    assert len(images) == result["tiles"]
    # Page size: the picture at 300 dpi.
    assert float(page.mediabox.width) == pytest.approx(result["width"] * 72 / 300, abs=0.01)
    first = xobjects[images[0]].get_object()
    assert first["/Filter"] == "/FlateDecode" and first["/DecodeParms"]["/Predictor"] == 15
    content = b"".join(part.get_object().get_data() for part in page["/Contents"])
    assert b" Do Q" in content and b" re" not in content.split(b"cm", 1)[0]


# ---------------------------------------------------------------------------
# The job, the plan and the download
# ---------------------------------------------------------------------------

def test_a_large_map_is_planned_exported_as_a_job_and_downloaded(continent, monkeypatch):
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.world_read import dispatch_world_read_route
    from world import region_maps as rm
    from world.jobs import JobRegistry, MemoryGate
    from world.storage import classify_path
    root = str(continent.parent)
    world_id = continent.name
    before = _hashes(continent)

    def get(path, **query):
        return dispatch_world_read_route(path, query={k: [str(v)] for k, v in query.items()},
                                         worlds_root=root)

    planned = get(f"/api/worlds/{world_id}/large-map/plan", number=1, size="4k", view="koppen",
                  format="pdf", layers="labels,places")
    assert planned.status == 200, planned.body
    body = json.loads(json.dumps(planned.body))
    assert max(body["width"], body["height"]) == 4096
    assert body["request"]["layers"] == ["labels", "places"]
    assert body["estimate"]["fits"] and body["estimate"]["seconds"] > 0
    assert body["estimate"]["disk_bytes"] > 0 and body["estimate"]["peak_bytes"] > 0
    # 4K of this small continent is its map enlarged, and the plan says so.
    native = max(body["subject"]["width"], body["subject"]["height"])
    assert body["detail"]["native_px"] == native < 4096
    assert body["detail"]["enlarged"] and body["detail"]["fills"] is None
    assert body["detail"]["times"] == pytest.approx(4096 / native, abs=0.01)
    assert get(f"/api/worlds/{world_id}/large-map/plan", number=1, size=20000).status == 400
    assert get(f"/api/worlds/{world_id}/large-map/plan", number=1, view="globes").status == 400
    assert get(f"/api/worlds/{world_id}/large-map/plan", number=9).status in (404, 409)

    registry = JobRegistry("large-maps-test", gate=MemoryGate())
    context = {"launch": registry.launch}

    def post(body):
        return dispatch_job_route(f"/api/worlds/{world_id}/large-map/export", body=body,
                                  worlds_root=root, context=context)

    choice = {"subject": {"kind": "continent", "number": 1}, "size": 1200, "format": "png",
              "view": "relief"}
    # What will not fit is refused with its estimate, and starts nothing.
    monkeypatch.setattr(rm, "machine_room", lambda _dir=None: {
        "disk_free_bytes": 10, "disk_total_bytes": 10, "memory_available_bytes": 64 * 1024 ** 3,
        "cpus": 8})
    refused = post(choice)
    assert refused.status == 409 and refused.body["refused"]
    assert refused.body["estimate"]["refusal"]["reason"] == "disk"
    assert world_id not in registry.jobs
    monkeypatch.undo()
    started = post(choice)
    assert started.status == 200, started.body
    deadline = time.time() + 300
    while registry.jobs[world_id]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.1)
    job = registry.jobs[world_id]
    assert job["status"] == "completed", job.get("error")
    assert job["kind"] == "large_map_export"
    made = job["outputs"]["large_map"]
    assert made["name"].endswith(".png") and made["format"] == "png"
    assert made["name"].endswith(" - Ostmark - Physical relief 1200 px.png")
    download = get(f"/api/worlds/{world_id}/large-map/download", id=made["id"])
    assert download.status == 200
    assert download.content_type == "image/png" and download.download_name == made["name"]
    with open(download.path, "rb") as handle:
        assert handle.read(8) == b"\x89PNG\r\n\x1a\n"
    relative = os.path.relpath(download.path, continent)
    assert classify_path(relative) == "derived_cache"
    assert get(f"/api/worlds/{world_id}/large-map/download", id="lm_0000000000000000").status == 409
    assert get(f"/api/worlds/{world_id}/large-map/download", id="../world").status == 400
    # The panel, opened again however it was left, is offered that file;
    # another map, or the whole world, has none of its own yet.
    latest = get(f"/api/worlds/{world_id}/large-map/latest", number=1)
    assert latest.status == 200
    assert {k: v for k, v in latest.body["latest"].items() if k != "finished_at"} == made
    assert latest.body["latest"]["finished_at"] > 0
    assert get(f"/api/worlds/{world_id}/large-map/latest", number=2).body == {"latest": None}
    assert get(f"/api/worlds/{world_id}/large-map/latest", scope="world").body == {"latest": None}
    assert get(f"/api/worlds/{world_id}/large-map/latest", region="nope").status == 400
    # The dock's card carries the file, so a reload still offers it.
    from world.jobs import job_card
    assert job_card(world_id, job)["outputs"] == {"large_map": made}
    # Exporting writes only its export cache, never the world's own files.
    after = {k: v for k, v in _hashes(continent).items() if not k.startswith(".export-cache")}
    assert after == before


def test_a_stopped_export_keeps_nothing(continent, tmp_path):
    request = _request(size=1024)
    export_id = lm.new_export_id()
    with pytest.raises(lm.LargeMapStopped):
        lm.run_export(str(continent), request, export_id, stop=lambda: True)
    assert not os.path.exists(lm.export_dir(str(continent), export_id))


def test_download_names_end_in_the_format_extension(continent):
    from world.download_names import download_name, name_extension
    subject = lm.subject_for(str(continent), {"kind": "continent", "number": 1})
    for fmt, extension in (("png", "png"), ("pdf", "pdf"), ("svg", "svg")):
        request = _request(format=fmt, size="16k", view="temperature", season="midwinter")
        title = lm.download_title(str(continent), subject, request)
        name = download_name(title, lm.FORMATS[fmt])
        assert name_extension(name) == extension and "16384 px" in name and "midwinter" in name


def test_a_map_that_is_the_world_is_named_once_and_a_round_sheet_says_so(monkeypatch):
    """A disc's large map was saved as "leonida - Leonida - Physical relief
    1024 px.png", the world named twice, and Render Studio's round sheet of
    it under the same name as the plain map of that size."""
    from types import SimpleNamespace
    from world import world_ids
    monkeypatch.setattr(world_ids, "export_stem", lambda _world_dir: "leonida")
    views = lambda: [{"id": "relief", "title": "Physical relief"}]  # noqa: E731
    disc = SimpleNamespace(name="Leonida", views=views)
    continent = SimpleNamespace(name="Continent 3", views=views)
    plain = {"view": "relief", "season": None, "long_px": 1024}
    assert lm.download_title("w", disc, plain) == "Leonida - Physical relief 1024 px"
    assert lm.download_title("w", disc, {**plain, "round": True}) \
        == "Leonida - Physical relief round sheet 1024 px"
    assert lm.download_title("w", continent, plain) \
        == "leonida - Continent 3 - Physical relief 1024 px"


def test_a_regions_estimate_follows_its_pixels_not_its_frames_cells():
    """The owner's 3,000 km disc (a 4,008-cell-square region frame) said
    "about 2 min" for a 1,024 px map that took 4 s: its frame's 16 million
    cells were charged as a continent's whole frame is read. Measured: 4.0 s
    at 1K, 9.9 s at 4K, 30.1 s at 8K; the estimate is within twice of each."""
    from types import SimpleNamespace
    frame = SimpleNamespace(w=4008, h=4008)
    for long_px, took in ((1024, 4.0), (2048, 5.4), (4096, 9.9), (8192, 30.1)):
        layout = lm.Layout(frame, long_px, 1.0)
        seconds = lm.estimate(layout, "png", {}, kind="region")["seconds"]
        assert took / 2 <= seconds <= took * 2, (long_px, seconds, took)
    # A continent's scene still reads its whole frame: the R6 measurement.
    continent = lm.estimate(lm.Layout(SimpleNamespace(w=1605, h=1462), 4096, 1.0), "png", {})
    assert 18.6 / 2 <= continent["seconds"] <= 18.6 * 2


def test_requests_are_checked():
    for bad in ({"size": 512}, {"size": "huge"}, {"format": "tiff"}, {"layers": ["sky"]},
                {"text_scale": 5}, {"subject": {"kind": "planet"}},
                {"subject": {"kind": "region", "id": "../x"}}):
        with pytest.raises(lm.LargeMapError):
            lm.clean_request({"subject": {"kind": "continent", "number": 1}, **bad})
    clean = lm.clean_request({"subject": {"kind": "continent", "number": "3"}, "size": "16K"})
    assert clean["long_px"] == 16384 and clean["text_scale"] == 2.0
    assert clean["layers"] == list(lm.DEFAULT_LAYERS)
    assert lm.clean_request({"subject": {"kind": "continent", "number": 3},
                             "size": 4096})["text_scale"] == 1.0


def test_pdf_streams_are_deflated_rows_the_pdf_can_read():
    rgb = np.random.default_rng(1).integers(0, 255, size=(9, 13, 3), dtype=np.uint8)
    rows = zlib.decompress(zlib.compress(writers.paeth_rows(rgb, None)))
    assert len(rows) == 9 * (13 * 3 + 1) and rows[0] == 4


def test_world_rivers_near_a_frame_follow_its_scale_and_take_cut_courses(tmp_path, monkeypatch):
    # A course the scale cuts carries its geometry as an array, whose truth
    # value raises: the export and the continent viewer both read one.
    from tests.test_dynamic_maps import _saved_world as _small_world
    from world import river_display, upsample
    from world.frames import LAEAFrame
    _small_world(tmp_path)
    rows = np.arange(1, 11)
    great = {"id": 0, "path": rows * 24 + 11,
             "geometry_xy": [[11.5, float(row) + 0.5] for row in rows],
             "path_drainage_km2": np.linspace(1e3, 4e6, rows.size), "basin_km2": 4e6,
             "upstream_reaches": [], "downstream_reach": -1, "stream_order": 4,
             "mean_discharge_m3s": 900.0}
    small = dict(great, id=1, path_drainage_km2=np.linspace(1e2, 2e4, rows.size),
                 basin_km2=2e4)
    monkeypatch.setattr(upsample, "saved_river_reaches", lambda *a, **k: [great, small])
    # Two systems: the six-system minimum would admit both at any scale.
    monkeypatch.setattr(river_display, "LEAST_SYSTEMS", 1)
    frame = LAEAFrame(0.0, -7.5, 100.0, 60, 60, 6371.0)
    # A picture of 20 km a pixel: the great river only, from part way up.
    lines = lm._world_lines(str(tmp_path), frame, "rivers", 20.0)
    assert len(lines) == 1 and len(lines[0][0]) < rows.size
    # Every river when the scale is not known.
    assert len(lm._world_lines(str(tmp_path), frame, "rivers")) == 2
    # The viewer sees the frame whole, 6,000 km over 1,400 pixels.
    overlays = cv.overlays_near(str(tmp_path), frame)
    assert len(overlays["rivers"]) == 1 and len(overlays["rivers"][0]["points"]) < rows.size


def _column_ink(lettering: "draw.Lettering", width: int, rows: int) -> np.ndarray:
    """Ink per column of one line drawn on white, in pixels of full ink."""
    scene = draw.Scene(width, rows)
    scene.add("names", [lettering])
    band = np.full((rows, width, 3), 255, np.uint8)
    draw.draw_band(scene, band, 0)
    return (255.0 - band[..., 0]).sum(axis=0) / 255.0


@pytest.mark.parametrize("face", ["sans", "caps", "italic"])
def test_narrow_letters_keep_their_ink_at_the_smallest_plate_size(face):
    """An l, an i or a 1 is a stem narrower than a pixel at the plates'
    smallest text (the cartouche's projection line on a region plate). Every
    glyph keeps its ink wherever it falls between pixels, near what a 4x
    drawing of the same line puts in those columns."""
    from world import region_atlas as ra
    text = "Oldbridge illicit 1111"
    size = 3.0 * ra.PLATE_PX / 1000.0
    ink = draw.rgba("rgb(0, 0, 0)")
    for step in range(16):
        x, y = 6.0 + step / 16.0, 12.3
        line = lm._text_line(text, face, size, x, y, ink)
        width = int(x + draw.text_width(face, text, size)) + 8
        small = _column_ink(line, width, 24)
        big = _column_ink(lm._text_line(text, face, size * 4, x * 4, y * 4, ink), width * 4, 96)
        reference = big.reshape(width, 4).sum(axis=1) / 16.0
        for ch, gx, _gy, _angle, _slot in line.glyphs:
            if not ch.strip():
                continue
            vertices, _codes, advance = draw.glyph(face, ch)
            left = gx - advance * size / 2 + vertices[:, 0].min() * size
            right = gx - advance * size / 2 + vertices[:, 0].max() * size
            columns = slice(int(math.floor(left)), int(math.ceil(right)))
            drawn, wanted = small[columns].sum(), reference[columns].sum()
            assert drawn >= 0.9 * wanted, (face, ch, step, drawn, wanted)


def test_an_ocean_name_arches_across_its_water_in_an_export():
    """Large maps arch an ocean's or a sea's straight name as the World map
    does on screen: highest at its middle, its ends where they were, each
    letter turned with the curve, and the bow kept within its type size."""
    size = 20.0
    glyphs = [(ch, 100.0 + 15.0 * i, 50.0, 0.0, 15.0) for i, ch in enumerate("THE LONG SEA")]
    bowed = lm.arched(glyphs, size)
    ys = [g[2] for g in bowed]
    angles = [g[3] for g in bowed]
    assert ys[0] == ys[-1] == 50.0
    middle = min(ys)
    assert 50.0 - size * 0.6 - 1e-9 <= middle < 50.0
    assert angles[0] > 0 > angles[-1] and abs(angles[0] + angles[-1]) < 1e-9
    assert [g[0] for g in bowed] == [g[0] for g in glyphs]
    # Too short to arch.
    assert lm.arched(glyphs[:2], size) == glyphs[:2]


def test_export_lettering_follows_the_look_and_letters_water_in_italic():
    """An ocean is set in the italic face, its capitals included, and in the
    water's ink; a look's halo is its own paper, and a dark look letters its
    names pale on a dark halo."""
    ocean = {"kind": "ocean", "upper": True, "italic": True}
    assert lm._face(ocean, False) == "italic" and lm._group(ocean) == "water"
    assert lm._face({"kind": "continent", "upper": True, "italic": False}, False) == "caps"
    name = {"id": "O1", "kind": "ocean", "class": "ocean", "group": "water", "priority": 98,
            "glyphs": [("A", 10.0, 10.0, 0.0, 8.0)], "face": "italic", "size": 14.0,
            "bold": False, "mark": None}
    _marks, (natural,) = lm._lettering_items([name], 1.0, False, "natural")
    _marks, (paper,) = lm._lettering_items([name], 1.0, False, "paper")
    _marks, (night,) = lm._lettering_items([name], 1.0, False, "night")
    assert natural.halo == lm.rgba(lm.HALO)
    assert paper.halo == lm.rgba(lm.LOOK_LETTERING["paper"]["halo"]) != natural.halo
    assert sum(night.ink[:3]) > 2.0 > sum(night.halo[:3])


def test_peak_heights_is_offered_only_where_the_export_names_summits():
    """A region's large map names its realms and towns, not its summits, so
    its Export panel leaves out Peak heights; the World map and continents
    keep it while their Names layer is offered."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    module = os.path.join(os.path.dirname(__file__), os.pardir, "web", "large-map-export.js")
    script = (f"const m=require({json.dumps(os.path.abspath(module))});"
              "const names=[{value:'coast'},{value:'labels'}], bare=[{value:'coast'}];"
              "process.stdout.write(JSON.stringify(["
              "m.offersPeakHeights({kind:'world'},names),"
              "m.offersPeakHeights({kind:'continent',number:1},names),"
              "m.offersPeakHeights({kind:'region',id:'r1'},names),"
              "m.offersPeakHeights({kind:'continent',number:1},bare)]));")
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [True, True, False, False]


def test_a_place_name_on_two_lines_is_lettered_line_by_line():
    """A crowded town's name the placement set on two lines beside its mark
    (world/continent_labels.py) is lettered on two lines in the export, each
    in the box the placement kept clear, magnified with the map."""
    from types import SimpleNamespace
    from test_continent_labels import _crowded_town
    placed, shape = _crowded_town("Saint Aldric upon Wendmere")
    layout = SimpleNamespace(scale=1.0, width=10_000, height=10_000, frame=None,
                             label_zoom=lambda zooms, long_px=None: (0, 2.0),
                             labels_long_px=lambda shape, origin: None)
    names, _zoom = lm.export_labels(placed, shape, layout)
    town = next(name for name in names if name["id"] == "t1")
    rows = sorted({round(g[2], 3) for g in town["glyphs"]})
    assert len(rows) == 2 and len(town["glyphs"]) == len("Saint Aldric") + len("upon Wendmere")
    assert "".join(g[0] for g in town["glyphs"]) == "Saint Aldricupon Wendmere"
    for (x0, y0, x1, y1), line in zip(town["boxes"][:2], ("Saint Aldric", "upon Wendmere")):
        inside = [g for g in town["glyphs"] if y0 <= g[2] <= y1]
        assert "".join(g[0] for g in inside) == line
        assert all(x0 - 1e-6 <= g[1] - g[4] / 2 and g[1] + g[4] / 2 <= x1 + 1e-6 for g in inside)


def test_render_studio_previews_a_continent_sheet_small_in_any_look(continent):
    """Render Studio on a continent map draws its sheet: the export's choices drawn
    1,024 pixels long in the look asked for, the World map's own look left alone,
    and nothing of the world written."""
    from studio_routes.world_actions import dispatch_world_action_route
    from world.presentation import load_presentation
    folder, world_id = str(continent.parent), continent.name
    before = _hashes(continent)
    look = load_presentation(str(continent)).get("map_style")

    def preview(**choices):
        body = {"subject": {"kind": "continent", "number": 1}, "size": "4k", "view": "relief",
                "layers": ["coast", "labels", "places", "furniture"], **choices}
        return dispatch_world_action_route(f"/api/worlds/{world_id}/large-map/preview",
                                           body=body, worlds_root=folder)

    plain = preview()
    assert plain.status == 200, getattr(plain, "body", None)
    assert plain.content_type == "image/png"
    picture = _read_png(plain.body)
    assert max(picture.shape[:2]) == lm.PREVIEW_PX
    night = preview(style="night", title="The North")
    assert night.status == 200
    assert not np.array_equal(_read_png(night.body), picture)
    assert preview(style="neon").status == 400
    assert load_presentation(str(continent)).get("map_style") == look
    assert _hashes(continent) == before


def test_a_disc_sheet_is_cut_round_past_its_edge():
    """A disc's round sheet is paper past the Edge's falls and mist; the disc and its
    rim are drawn as they were, and a map that is not a disc is never cut."""
    from types import SimpleNamespace
    frame = SimpleNamespace(x_min_km=-100.0, y_max_km=100.0, cell_km=1.0, w=200, h=200)
    layout = SimpleNamespace(frame=frame, scale=1.0, km_per_px=lambda: 1.0)
    disc = SimpleNamespace(disc={"rim_km": 80.0}, map_style="natural")
    rgb = np.full((200, 200, 3), 9, dtype=np.uint8)
    cut = lm.round_sheet(disc, layout, 0, 0, rgb)
    assert tuple(cut[0, 0]) == lm.SHEET_PAPER
    assert tuple(cut[100, 100]) == (9, 9, 9) and tuple(cut[100, 21]) == (9, 9, 9)
    assert lm.round_sheet(SimpleNamespace(map_style="natural"), layout, 0, 0, rgb) is rgb
    assert lm.clean_request({"subject": {"kind": "region", "id": "r0123456789"},
                             "round": True})["round"] is True


def test_a_disc_export_draws_no_coast_or_symbol_past_its_rim():
    """A disc's frame is square round it, so its corners hold the hidden globe's
    ground: its coast is cut at the rim and its reefs are left off (seen on the
    owner's disc world, Delta V16: island outlines and reefs on the dark past the
    Edge and on a round sheet's paper). A map that is not a disc keeps all of it."""
    from types import SimpleNamespace
    frame = SimpleNamespace(x_min_km=-100.0, y_max_km=100.0, cell_km=1.0, w=200, h=200)
    layout = SimpleNamespace(frame=frame, scale=2.0, km_per_px=lambda: 0.5)
    layout.px = lambda points: lm.Layout.px(layout, points)
    # A coast running out across the rim, and an island wholly past it.
    across = np.array([[0.0, 0.0], [40.0, 0.0], [70.0, 0.0], [90.0, 0.0], [95.0, 10.0]])
    island = np.array([[90.0, 90.0], [95.0, 90.0], [95.0, 95.0], [90.0, 90.0]])

    def coast():
        return [across, island]
    disc = SimpleNamespace(disc={"rim_km": 80.0}, coast=coast)
    lines = lm.coast_lines(disc, layout, lambda: False)
    assert len(lines) == 1 and len(lines[0]) == 3
    assert np.allclose(lines[0][-1], layout.px(np.array([[70.0, 0.0]]))[0])
    # Symbols are kept or left off by the same test.
    past = lm._past_rim(disc, layout)
    points = layout.px(np.array([[0.0, 79.0], [0.0, 81.0], [-60.0, -60.0]]))
    assert past(points).tolist() == [False, True, True]
    globe = SimpleNamespace(coast=coast)
    assert len(lm.coast_lines(globe, layout, lambda: False)) == 2
    assert lm._past_rim(globe, layout) is None


def test_map_names_style_carries_to_the_geographic_export(continent, tmp_path):
    from world.presentation import load_presentation, save_presentation

    world = str(continent)
    previous = load_presentation(world).get("map_names", {})
    request = _request(size=2048, format="svg", layers=["labels", "places"])
    try:
        save_presentation(world, {"map_names": {"scale": 125, "font": "sans",
                          "outline": "none", "background": "on", "opacity": 40}})
        target = str(tmp_path / "name-style.svg")
        result = lm.export(world, request, target)
        assert result["counts"]["names"] > 0
        svg = ET.parse(target).getroot()
        ns = {"s": "http://www.w3.org/2000/svg"}
        layer = svg.find("s:g[@id='names']", ns)
        assert layer is not None
        assert layer.findall(".//s:path[@fill-opacity='0.4']", ns)
        assert not layer.findall(".//s:use[@stroke-width]", ns)
    finally:
        save_presentation(world, {"map_names": previous})
