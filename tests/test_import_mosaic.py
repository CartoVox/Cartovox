"""Several map files of one world, combined into one picture (world/import_mosaic.py).

Sections are cut from one generated relief picture, so the truth is known:
where each came from, and what the whole looked like.
"""
from __future__ import annotations

import base64
import io
import math

import cv2
import numpy as np
import pytest
from PIL import Image

from world import import_mosaic as mosaic


def relief_map(width: int = 1600, height: int = 1000, seed: int = 7):
    """A shaded, tinted relief picture with land and sea: plenty of detail."""
    rng = np.random.default_rng(seed)
    field = np.zeros((height, width))
    for octave in range(1, 8):
        cells = 2 ** octave
        noise = rng.standard_normal((cells + 1, int(cells * width / height) + 1))
        layer = np.asarray(Image.fromarray(noise.astype(np.float32), mode="F").resize(
            (width, height), Image.Resampling.BICUBIC))
        field += layer / (1.6 ** octave)
    field = (field - field.min()) / np.ptp(field)
    land = field > 0.52
    gy, gx = np.gradient(field * 60)
    shade = np.clip(0.75 + (gx - gy) * 0.9, 0.3, 1.2)
    t = np.clip((field - 0.52) / 0.48, 0, 1)[..., None]
    land_rgb = (1 - t) * np.array([96, 150, 80]) + t * np.array([200, 170, 120])
    sea_rgb = np.array([40, 90, 160]) + (field[..., None] / 0.52) * np.array([40, 50, 50])
    rgb = np.where(land[..., None], land_rgb * shade[..., None], sea_rgb)
    return np.clip(rgb, 0, 255).astype(np.uint8), land


def land_of(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(int)
    return (rgb[..., 2] - rgb[..., 0]) < 40


def encode(array: np.ndarray, fmt: str = "PNG", quality: int = 88) -> bytes:
    out = io.BytesIO()
    Image.fromarray(array).save(out, format=fmt, **({"quality": quality} if fmt == "JPEG" else {}))
    return out.getvalue()


def section(index: int, data: bytes, name: str = "", transform=None) -> dict:
    entry = {"index": index, "name": name or f"quarter-{index + 1}.jpg", "data": data,
             "sha256": f"{index:064d}"}
    if transform is not None:
        entry["transform"] = transform
    return entry


ROTATION, SCALE = 7.0, 0.9
X_CUTS = ((0, 900), (700, 1600))
Y_CUTS = ((0, 600), (400, 1000))


def overlapping_quarters():
    """A 2x2 of overlapping quarters, the last rotated 7 degrees and scaled
    0.9, all JPEG. Returns the sections, the picture and, per section, the
    matrix taking its pixels to the original picture's."""
    rgb, land = relief_map()
    sections, truths = [], []
    for row, (y0, y1) in enumerate(Y_CUTS):
        for column, (x0, x1) in enumerate(X_CUTS):
            tile = rgb[y0:y1, x0:x1]
            to_original = np.array([[1, 0, x0], [0, 1, y0], [0, 0, 1.0]])
            if (row, column) == (1, 1):
                h, w = tile.shape[:2]
                # Rotate about the centre and shrink, into a frame big enough.
                forward = cv2.getRotationMatrix2D((w / 2, h / 2), ROTATION, SCALE)
                box = cv2.transform(np.array([[[0, 0], [w, 0], [w, h], [0, h]]], np.float32),
                                    forward)[0]
                low = box.min(axis=0)
                forward[:, 2] -= low
                size = tuple(int(math.ceil(v)) for v in box.max(axis=0) - low)
                # White paper where the turned scan does not reach.
                tile = cv2.warpAffine(tile, forward, size, flags=cv2.INTER_LINEAR,
                                      borderValue=(255, 255, 255))
                to_original = to_original @ np.linalg.inv(np.vstack([forward, [0, 0, 1]]))
            sections.append(section(len(sections), encode(tile, "JPEG")))
            truths.append(to_original)
    return sections, rgb, land, truths


def _apply(matrix, points):
    return mosaic._apply(matrix, points)


def test_overlapping_quarters_are_placed_within_two_pixels_and_half_a_degree():
    sections, _rgb, _land, truths = overlapping_quarters()
    result = mosaic.match_sections(sections)
    assert all(p["matched"] for p in result["pairs"]), result["pairs"]
    assert all(p["confidence"] > 0.6 for p in result["pairs"])
    placements = result["placements"]
    assert all(p["placed"] for p in placements)
    assert sum(p["anchor"] for p in placements) == 1
    # Compare in the original picture's frame: the mosaic plane is the
    # anchor's, so carry every placement through the anchor's truth.
    anchor = next(p["index"] for p in placements if p["anchor"])
    to_original = truths[anchor]
    worst_px = worst_deg = 0.0
    for placement, truth, entry in zip(placements, truths, result["sections"]):
        estimate = to_original @ mosaic.transform_matrix(placement["transform"])
        grid = np.array([[x, y] for x in np.linspace(0, entry["width"] - 1, 7)
                         for y in np.linspace(0, entry["height"] - 1, 7)])
        error = np.linalg.norm(_apply(estimate, grid) - _apply(truth, grid), axis=1)
        worst_px = max(worst_px, float(error.max()))
        true_angle = math.degrees(math.atan2(truth[1, 0], truth[0, 0]))
        worst_deg = max(worst_deg, abs(placement["transform"]["rotation"] - true_angle))
    assert worst_px <= 2.0, worst_px
    assert worst_deg <= 0.5, worst_deg
    turned = placements[3]["transform"]
    assert abs(turned["scale"] - 1 / SCALE) < 0.005
    assert abs(abs(turned["rotation"]) - ROTATION) < 0.5


def test_manual_stack_respects_order_alpha_and_excluded_files():
    front = np.full((60, 80, 4), [240, 0, 0, 255], dtype=np.uint8)
    front[:, :20, 3] = 0
    front[:, 20:40, 3] = 128
    back = np.full_like(front, [0, 0, 240, 255])
    first = section(0, encode(front))
    last = section(1, encode(back))
    excluded = dict(last, include=False)

    def combined(parts):
        result = mosaic.build_mosaic(parts, blend="stack", trim=False)
        with Image.open(io.BytesIO(result["png"])) as image:
            return np.array(image)

    pixels = combined([excluded, first, last])
    np.testing.assert_array_equal(pixels[30, [10, 30, 60], :3],
                                  [[0, 0, 240], [120, 0, 120], [240, 0, 0]])
    np.testing.assert_array_equal(combined([last, first])[30, 60, :3], [0, 0, 240])


def test_the_combined_picture_matches_the_original():
    sections, rgb, land, truths = overlapping_quarters()
    result = mosaic.match_sections(sections)
    placed = [{**s, "transform": p["transform"]} for s, p in zip(sections, result["placements"])]
    built = mosaic.build_mosaic(placed)
    picture = np.asarray(Image.open(io.BytesIO(built["png"])).convert("RGBA"))
    assert picture.shape[:2] == (built["height"], built["width"])
    # Every mosaic pixel, carried back into the original picture.
    anchor = next(p["index"] for p in result["placements"] if p["anchor"])
    plane_to_original = truths[anchor]
    rows, cols = np.mgrid[0:built["height"], 0:built["width"]]
    plane = np.stack([cols.ravel() / built["scale"] + built["origin"][0],
                      rows.ravel() / built["scale"] + built["origin"][1]], axis=1)
    original = np.rint(_apply(plane_to_original, plane)).astype(int)
    inside = ((original[:, 0] >= 0) & (original[:, 0] < rgb.shape[1])
              & (original[:, 1] >= 0) & (original[:, 1] < rgb.shape[0]))
    known = picture[..., 3].ravel() > 0
    use = inside & known
    ours = land_of(picture[..., :3]).ravel()[use]
    theirs = land[original[use, 1], original[use, 0]]
    iou = (ours & theirs).sum() / max((ours | theirs).sum(), 1)
    assert iou >= 0.97, iou
    # The overlaps alone, where two or more quarters were blended.
    covered = np.zeros(rgb.shape[:2], int)
    for y0, y1 in Y_CUTS:
        for x0, x1 in X_CUTS:
            covered[y0:y1, x0:x1] += 1
    shared = covered[original[use, 1], original[use, 0]] >= 2
    overlap_iou = ((ours & theirs)[shared].sum()
                   / max((ours | theirs)[shared].sum(), 1))
    assert overlap_iou >= 0.97, overlap_iou
    # The whole picture came back: nearly all of it is known.
    assert inside[known].mean() > 0.98
    assert known[inside].mean() > 0.98
    # Provenance: every quarter supplied part of it.
    assert [s["name"] for s in built["sections"]] == [s["name"] for s in sections]
    assert all(s["share"] > 0.1 for s in built["sections"])
    assert abs(sum(s["share"] for s in built["sections"]) - built["known_share"]) < 1e-3
    marker = Image.open(io.BytesIO(built["png"])).info.get(mosaic.MOSAIC_PNG_KEY)
    assert mosaic.read_marker({mosaic.MOSAIC_PNG_KEY: marker})["gaps"] == "unknown"


def test_sections_that_do_not_overlap_are_reported_unmatched_and_a_grid_reassembles_them():
    rgb, _land = relief_map(1200, 800, seed=11)
    quarters = [rgb[y:y + 400, x:x + 600] for y in (0, 400) for x in (0, 600)]
    sections = [section(i, encode(q), f"q{i + 1}.png") for i, q in enumerate(quarters)]
    result = mosaic.match_sections(sections)
    assert not any(p["matched"] for p in result["pairs"])
    assert all(p.get("reason") for p in result["pairs"])
    assert sum(p["placed"] for p in result["placements"]) == 0
    assert "No two sections overlap" in result["summary"]
    # Lined up to the right, never on top of each other.
    boxes = [mosaic._apply(mosaic.transform_matrix(p["transform"]),
                           mosaic.corners(600, 400)) for p in result["placements"]]
    for first in range(4):
        for second in range(first + 1, 4):
            a, b = boxes[first], boxes[second]
            assert a[:, 0].max() <= b[:, 0].min() or b[:, 0].max() <= a[:, 0].min()
    grid = mosaic.grid_arrangement([(600, 400)] * 4, rows=2, columns=2, order="rows")
    placed = [{**s, "transform": t} for s, t in zip(sections, grid)]
    built = mosaic.build_mosaic(placed, blend="best")
    picture = np.asarray(Image.open(io.BytesIO(built["png"])).convert("RGBA"))
    assert picture.shape[:2] == rgb.shape[:2]
    assert (picture[..., 3] == 255).all()
    assert np.array_equal(picture[..., :3], rgb)
    # Down-then-across puts the second file below the first.
    columns_first = mosaic.grid_arrangement([(600, 400)] * 4, 2, 2, order="columns")
    assert (columns_first[1]["x"], columns_first[1]["y"]) == (0.0, 400.0)
    assert mosaic.grid_arrangement([(10, 10)] * 3, 1, 2)[2] is None


def test_gaps_stay_unknown_and_the_marker_says_how_to_read_them():
    rgb, _land = relief_map(800, 400, seed=3)
    left, right = rgb[:, :300], rgb[:, 500:]
    sections = [section(0, encode(left), "west.png", {"x": 0, "y": 0}),
                section(1, encode(right), "east.png", {"x": 500, "y": 0})]
    built = mosaic.build_mosaic(sections, gaps="sea")
    picture = np.asarray(Image.open(io.BytesIO(built["png"])).convert("RGBA"))
    assert picture.shape[:2] == (400, 800)
    assert (picture[:, 305:495, 3] == 0).all()
    assert (picture[:, :295, 3] == 255).all() and (picture[:, 505:, 3] == 255).all()
    assert abs(built["known_share"] - 600 / 800) < 0.01
    # The gap is filled with the neighbours' colours for the readers, not black.
    assert picture[:, 305:495, :3].mean() > 40
    image = Image.open(io.BytesIO(built["png"]))
    assert mosaic.read_marker(image.info)["gaps"] == "sea"


def test_the_combined_picture_is_bounded_in_size_and_bytes():
    rgb, _land = relief_map(900, 600, seed=5)
    sections = [section(0, encode(rgb), "a.png", {"x": 0, "y": 0, "scale": 12.0}),
                section(1, encode(rgb), "b.png", {"x": 10800, "y": 0, "scale": 12.0})]
    built = mosaic.build_mosaic(sections, max_side=2048, max_pixels=1_000_000)
    assert max(built["width"], built["height"]) <= 2048
    assert built["width"] * built["height"] <= 1_000_000 * 1.01
    default = mosaic.build_mosaic(sections)
    assert max(default["width"], default["height"]) <= mosaic.MAX_MOSAIC_SIDE
    assert default["width"] * default["height"] <= mosaic.MAX_MOSAIC_PIXELS * 1.01
    small = mosaic.build_mosaic(sections, max_bytes=400_000)
    assert len(small["png"]) <= 400_000
    assert small["width"] < default["width"]


def test_matching_and_building_are_deterministic():
    sections, *_ = overlapping_quarters()
    first = mosaic.match_sections(sections)
    second = mosaic.match_sections(sections)
    assert first["placements"] == second["placements"]
    assert first["pairs"] == second["pairs"]
    placed = [{**s, "transform": p["transform"]} for s, p in zip(sections, first["placements"])]
    assert mosaic.build_mosaic(placed)["sha256"] == mosaic.build_mosaic(placed)["sha256"]


def test_coordinates_place_sections_by_their_own_extent():
    sizes = [(400, 200), (200, 200)]
    placed = mosaic.coordinate_arrangement(sizes, [
        {"west": -20, "east": 20, "south": 0, "north": 20},
        {"west": 20, "east": 30, "south": 10, "north": 20}])
    first, second = placed["transforms"]
    assert placed["extent"] == {"west": -20, "east": 30, "south": 0, "north": 20}
    ppd = placed["pixels_per_degree"]
    assert ppd == 20.0
    assert (first["x"], first["y"], first["scale"]) == (0.0, 0.0, 2.0)
    assert first["aspect"] == 1.0
    assert second["x"] == 40 * ppd and second["y"] == 0
    assert second["scale"] == pytest.approx(10 * ppd / 200)
    assert second["aspect"] == pytest.approx((10 * ppd / 200) / second["scale"])
    # Across the date line.
    assert mosaic.normalise_bounds({"west": 170, "east": -170, "south": 0, "north": 5})["east"] == 190
    assert mosaic.normalise_bounds({"west": 0, "east": 10, "south": 5, "north": 5}) is None


def test_sections_are_refused_with_their_name():
    with pytest.raises(ValueError, match="Choose the map files"):
        mosaic.decode_sections([], 1000)
    with pytest.raises(ValueError, match="north.png"):
        mosaic.decode_sections([{"name": "north.png", "data_url": "nope"}], 1000)
    payload = "data:image/png;base64," + base64.b64encode(b"x" * 600).decode()
    with pytest.raises(ValueError, match="together are larger"):
        mosaic.decode_sections([{"name": "a.png", "data_url": payload}] * 2, 1000)
    with pytest.raises(ValueError, match="at most"):
        mosaic.decode_sections([{"name": "a.png", "data_url": payload}] * 13, 10 ** 9)
    decoded = mosaic.decode_sections([{"name": "a.png", "data_url": payload,
                                       "transform": {"x": "3", "scale": float("nan")}}], 10 ** 6)
    assert decoded[0]["transform"]["x"] == 3.0 and decoded[0]["transform"]["scale"] == 1.0


def _two_sections_with_a_gap(gaps: str = "unknown"):
    rgb, land = relief_map(800, 400, seed=3)
    sections = [section(0, encode(rgb[:, :300]), "west.png", {"x": 0, "y": 0}),
                section(1, encode(rgb[:, 500:]), "east.png", {"x": 500, "y": 0})]
    return mosaic.build_mosaic(sections, gaps=gaps), land


def test_the_importer_reads_a_gap_as_neither_land_nor_sea():
    from world import import_workshop
    built, land = _two_sections_with_a_gap("unknown")
    # Transparency here is "no section", so the picture is a colour map,
    # never a land silhouette, and the gap is not land.
    report = import_workshop.inspect(built["png"], "combined-map.png", complete_world=True)
    assert report["using_kind"] != "transparent-mask"
    assert report["mosaic"]["uncovered_read_as"] == "generated"
    assert 0.2 < report["mosaic"]["uncovered_share"] < 0.3
    assert [part["name"] for part in report["mosaic"]["sections"]] == ["west.png", "east.png"]
    rows = {row["what"] for row in report["report"]["transformed"]}
    assert "Combined picture" in rows
    prepared = import_workshop.prepare_generation(
        built["png"], "combined-map.png", kind="colour-map", complete_world=True)
    picture = np.asarray(Image.open(io.BytesIO(prepared["data"])).convert("RGBA"))
    top, left, bottom, right = prepared["report"]["world_completion"]["placed_bounds_pixels"]
    placed = picture[top:bottom, left:right]
    width = right - left
    # The gap's columns are outside the coverage: generated with the world.
    gap = placed[:, round(width * 0.42):round(width * 0.58), 3]
    assert (gap == 0).mean() > 0.95
    sides = np.concatenate([placed[:, :round(width * 0.3), 3], placed[:, -round(width * 0.3):, 3]], 1)
    assert (sides == 255).mean() > 0.95
    # The land on either side is the sections' own.
    ours = placed[..., 0] > 128
    theirs = np.asarray(Image.fromarray(land).resize((width, bottom - top), Image.Resampling.NEAREST))
    for columns in (slice(0, round(width * 0.35)), slice(round(width * 0.65), width)):
        a, b = ours[:, columns], theirs[:, columns]
        assert (a & b).sum() / max((a | b).sum(), 1) > 0.9
    page = prepared["report"]["import_report"]["markdown"]
    assert "Combined from these map files" in page and "west.png" in page
    assert prepared["report"]["mosaic"]["sections"][1]["name"] == "east.png"


def test_a_gap_the_author_calls_sea_is_sea():
    from world import import_workshop
    built, _land = _two_sections_with_a_gap("sea")
    prepared = import_workshop.prepare_generation(
        built["png"], "combined-map.png", kind="colour-map", complete_world=True)
    picture = np.asarray(Image.open(io.BytesIO(prepared["data"])).convert("RGBA"))
    top, left, bottom, right = prepared["report"]["world_completion"]["placed_bounds_pixels"]
    placed = picture[top:bottom, left:right]
    width = right - left
    gap = placed[:, round(width * 0.42):round(width * 0.58)]
    assert (gap[..., 3] == 255).all()
    assert (gap[..., 0] < 128).all()          # water, not land
    assert prepared["report"]["mosaic"]["uncovered_read_as"] == "sea"


def test_the_route_matches_then_builds(tmp_path, monkeypatch):
    from studio_routes.actions import dispatch_action_route
    # The combined picture is kept as an upload (IM-1), in the data root.
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    sections, *_ = overlapping_quarters()
    payload = [{"name": s["name"], "data_url": "data:image/jpeg;base64,"
                + base64.b64encode(s["data"]).decode()} for s in sections]
    context = {"worlds_root": lambda: str(tmp_path)}
    matched = dispatch_action_route("/api/import-workshop/mosaic", context=context,
                                    body={"step": "match", "sections": payload})
    assert matched.status == 200, matched.body
    body = matched.body
    assert len(body["pairs"]) == 6 and all(p["matched"] for p in body["pairs"])
    placed = [{**entry, "transform": placement["transform"]}
              for entry, placement in zip(payload, body["placements"])]
    built = dispatch_action_route("/api/import-workshop/mosaic", context=context, body={
        "step": "build", "sections": placed, "gaps": "sea", "pairs": body["pairs"]})
    assert built.status == 200, built.body
    assert built.body["data_url"].startswith("data:image/png;base64,")
    record = built.body["arrangement"]
    assert record["gaps"] == "sea" and len(record["sections"]) == 4
    assert record["pairs"][0]["matched"] is True
    assert "png" not in record
    refused = dispatch_action_route("/api/import-workshop/mosaic", context=context,
                                    body={"step": "stitch", "sections": payload})
    assert refused.status == 400
    no_files = dispatch_action_route("/api/import-workshop/mosaic", context=context,
                                     body={"step": "match", "sections": []})
    assert no_files.status == 400 and "Choose the map files" in no_files.body["error"]


def test_a_generated_world_keeps_the_files_and_its_recipe_can_arrange_them_again(tmp_path):
    """The generate route keeps each file whose hash the picture names, and a
    saved world's recipe carries the arrangement back to the studio."""
    import json
    import os

    from studio_routes.jobs import _terrain_upload
    from world import world_recipe as wr
    from world.manifest import ensure_manifest, record_revision

    rgb, _land = relief_map(800, 400, seed=3)
    west, east = encode(rgb[:, :450]), encode(rgb[:, 350:])
    # Real hashes, as the route computes them.
    built = mosaic.build_mosaic([
        {"index": 0, "name": "west.png", "data": west, "transform": {"x": 0, "y": 0}},
        {"index": 1, "name": "east.png", "data": east, "transform": {"x": 350, "y": 0}}], blend="stack")
    to_url = lambda data: "data:image/png;base64," + base64.b64encode(data).decode()
    stale = encode(rgb[:10, :10])
    upload = {
        "name": "combined-map.png", "data_url": to_url(built["png"]),
        "interpretation": {"confirmed": True, "kind": "colour-map"},
        "mosaic": {"sections": [
            {"name": "west.png", "data_url": to_url(west), "transform": {"x": 0, "y": 0}},
            {"name": "east.png", "data_url": to_url(east), "transform": {"x": 350, "y": 0}},
            {"name": "stray.png", "data_url": to_url(stale), "transform": {"x": 9, "y": 9}},
        ]},
    }
    prepared = _terrain_upload(upload, str(tmp_path))
    report = prepared["preparation"]["report"]
    assert report["mosaic"]["files_kept"] == ["source_section_01.png", "source_section_02.png"]
    kept = dict(prepared["preparation"]["guide_files"])
    assert kept["source_section_01.png"] == west and kept["source_section_02.png"] == east
    assert "stray.png" not in json.dumps(report["mosaic"])

    # As generation leaves the folder: the files beside the report.
    world_dir = tmp_path / "world"
    world_dir.mkdir()
    (world_dir / "source_map_original.png").write_bytes(built["png"])
    (world_dir / "source_heightfield.png").write_bytes(prepared["bytes"])
    for name, data in kept.items():
        (world_dir / name).write_bytes(data)
    (world_dir / "terrain_import_recipe.json").write_text(json.dumps(report))
    (world_dir / "world_config.json").write_text(json.dumps({"seed": 5}))
    ensure_manifest(str(world_dir), world_id="world_m", seed=5, preset="balanced", name="M")
    record_revision(str(world_dir), kind="generation", label="Initial generation",
                    extra={"terrain_import": report})
    recipe = wr.build_recipe(str(world_dir))
    arrangement = recipe["terrain_import"]["mosaic"]
    assert [part["name"] for part in arrangement["sections"]] == ["west.png", "east.png"]
    assert all(part["data_url"].startswith("data:image/png;base64,") for part in arrangement["sections"])
    assert arrangement["sections"][1]["transform"]["x"] == 350
    # And the studio's own normaliser lets it through, bounded.
    checked = wr.normalise_recipe(recipe)
    assert [p["name"] for p in checked["recipe"]["terrain_import"]["mosaic"]["sections"]] == \
        ["west.png", "east.png"]
    assert checked["recipe"]["terrain_import"]["mosaic"]["options"]["blend"] == "stack"
    tight = wr.normalise_recipe(recipe, max_terrain_bytes=len(built["png"]) + 10)
    carried = tight["recipe"]["terrain_import"]["mosaic"]["sections"]
    assert all("data_url" not in part for part in carried)
    assert any("too large to carry" in note for note in tight["notes"])
