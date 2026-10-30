"""A region world's atlas, gazetteer, writing and large map (docs/region-worlds.md,
phase R5): plates framed on the region, each division and each town; the
region's places and divisions in the writer's gazetteer, linked scenes at
them; a division's focus; and the region's own names, roads and divisions in
its large map."""

import json

import numpy as np
import pytest

from tests.test_region_maps import small_levels  # noqa: F401
from tests.test_region_peoples import settled  # noqa: F401
from world import large_maps as lm
from world import region_atlas as ra
from world import region_gazetteer as rgz


def _region_world(world, rid):
    """Make the settled test world a region world whose home is ``rid``."""
    from world.manifest import update_manifest
    update_manifest(str(world), {"region_world": {
        "schema_version": 1, "stage": "region", "region": rid, "level": "standard",
        "size": {"width": 140, "height": 120, "unit": "km", "width_km": 140, "height_km": 120}}})


# ---------------------------------------------------------------------------
# Plates
# ---------------------------------------------------------------------------

def test_a_window_is_grown_to_its_aspect_and_kept_inside_the_frame():
    assert ra._fit((10, 20, 10, 50), 100, 100) == (2, 27, 10, 50)
    # Near an edge it moves inside rather than shrinking.
    top, bottom, left, right = ra._fit((-10, 30, 90, 130), 100, 100, 1.0)
    assert (top, left) == (0, 60) and (bottom, right) == (40, 100)
    # Larger than the frame, it is the frame.
    assert ra._fit((-50, 150, -50, 150), 100, 80) == (0, 80, 0, 100)


def test_the_series_is_the_region_then_each_division_then_each_town(settled):  # noqa: F811
    world, rid, record, _before = settled
    plates = ra.series(record, "Kerrow Fells")
    width, height = record["frame"]["width"], record["frame"]["height"]
    kinds = [p["kind"] for p in plates]
    assert kinds[0] == "region" and plates[0]["window"] == [0, height, 0, width]
    divisions = [p for p in plates if p["kind"] == "division"]
    towns = [p for p in plates if p["kind"] == "town"]
    assert kinds == ["region"] + ["division"] * len(divisions) + ["town"] * len(towns)
    assert len(divisions) == len(record["divisions"]) and divisions
    major = [p for p in record["places"] if p["class"] in ra.MAJOR_CLASSES]
    assert len(towns) == min(len(major), ra.MAX_TOWNS) and towns
    for plate in divisions:
        division = next(d for d in record["divisions"] if d["id"] == plate["feature"])
        r0, r1, c0, c1 = plate["window"]
        assert 0 <= r0 < r1 <= height and 0 <= c0 < c1 <= width
        # The whole division is on its plate.
        points = np.asarray([p for ring in division["outline"] for p in ring])
        assert c0 <= points[:, 0].min() * width and points[:, 0].max() * width <= c1
        assert r0 <= points[:, 1].min() * height and points[:, 1].max() * height <= r1
        # Never a sliver: as wide as the frame allows.
        rows, cols = r1 - r0, c1 - c0
        assert min(rows, cols) >= min(ra.MIN_ASPECT * max(rows, cols) - 1, min(width, height) - 1)
        assert division["name"] == plate["title"] and record["term"] in plate["subtitle"]
    for plate in towns:
        place = next(p for p in record["places"] if p["id"] == plate["feature"])
        r0, r1, c0, c1 = plate["window"]
        assert r0 <= place["at"][1] * height <= r1 and c0 <= place["at"][0] * width <= c1
        assert abs((r1 - r0) - (c1 - c0)) <= 1


def test_a_division_plate_is_drawn_with_its_outline_and_kept(settled, monkeypatch):  # noqa: F811
    world, rid, record, _before = settled
    monkeypatch.setattr(ra, "PLATE_PX", 1024)
    atlas = ra.plates(str(world), rid, "standard")
    assert [p["id"] for p in atlas["plates"]][0] == "region"
    division = next(p for p in atlas["plates"] if p["kind"] == "division")
    path = ra.plate_png(str(world), rid, "standard", division["id"])
    from PIL import Image
    with Image.open(path) as image:
        pixels = np.asarray(image.convert("RGB")).astype(int)
    r0, r1, c0, c1 = division["window"]
    assert max(pixels.shape[:2]) == 1024
    assert abs(pixels.shape[1] / pixels.shape[0] - (c1 - c0) / (r1 - r0)) < 0.02
    # The carmine outline is drawn.
    red = (pixels[..., 0] > 150) & (pixels[..., 1] < 70) & (pixels[..., 2] < 90)
    assert red.sum() > 200
    # Read back, not drawn again; its thumbnail is small.
    assert ra.plate_png(str(world), rid, "standard", division["id"]) == path
    thumb = ra.plate_png(str(world), rid, "standard", division["id"], thumb=True)
    with Image.open(thumb) as image:
        assert max(image.size) == ra.THUMB_PX
    with pytest.raises(ra.PlateNotFound):
        ra.plate_png(str(world), rid, "standard", "division-nowhere")


def test_a_plate_is_lettered_in_the_readers_interface_language(settled, monkeypatch):  # noqa: F811
    from world.ui_text import say
    world, rid, record, _before = settled
    monkeypatch.setattr(ra, "PLATE_PX", 1024)
    drawn = []
    real = lm.furniture

    def spy(*args, **kwargs):
        shapes, texts, boxes = real(*args, **kwargs)
        drawn.append(["".join(glyph[0] for glyph in text.glyphs) for text in texts])
        return shapes, texts, boxes
    monkeypatch.setattr(lm, "furniture", spy)

    english = ra.plates(str(world), rid, "standard")
    german = ra.plates(str(world), rid, "standard", "de")
    plate = next(p for p in german["plates"] if p["kind"] == "division")
    same = next(p for p in english["plates"] if p["id"] == plate["id"])
    # The list says each subtitle in the reader's language from its message;
    # a German picture is a picture of its own.
    assert plate["subtitle"] == same["subtitle"] and plate["i18n"]["subtitle"]["key"]
    assert plate["revision"] != same["revision"]
    subtitle = next(p for p in ra.series(record, german["name"]) if p["id"] == plate["id"])["subtitle"]
    expected = say(subtitle, "de")
    assert expected != str(subtitle)

    path = ra.plate_png(str(world), rid, "standard", plate["id"], code="de")
    words = drawn[-1]
    assert expected in words and str(subtitle) not in words
    assert any(word.startswith("Flächentreue Azimutalprojektion nach Lambert") for word in words)
    assert any(word.endswith(" Meilen") for word in words) and not any(word.endswith(" miles") for word in words)
    # The author's names are drawn as written.
    assert plate["title"] in words

    # English stays as it was, kept apart: neither picture replaces the other.
    english_path = ra.plate_png(str(world), rid, "standard", plate["id"])
    assert any(word.startswith("Lambert azimuthal equal-area") for word in drawn[-1])
    assert str(subtitle) in drawn[-1]
    assert english_path != path and f"{ra.ATLAS_DIR}/de/" in path.replace("\\", "/")
    assert ra.plate_png(str(world), rid, "standard", plate["id"], code="de") == path
    assert len(drawn) == 2


# ---------------------------------------------------------------------------
# The large map of a region
# ---------------------------------------------------------------------------

def test_a_region_large_map_has_its_own_names_roads_and_divisions(settled):  # noqa: F811
    world, rid, record, _before = settled
    subject = lm.subject_for(str(world), {"kind": "region", "id": rid, "level": "standard"})
    placed = subject.labels()
    assert placed and [row["id"] for row in placed["placed"]["labels"]] == [
        row["id"] for row in record["labels"]["labels"]]
    assert len(subject.roads()) == len([r for r in record["roads"] if len(r["path"]) >= 2])
    assert len(subject.borders()) == sum(len(d["outline"]) for d in record["divisions"])
    request = lm.clean_request({"subject": {"kind": "region", "id": rid, "level": "standard"},
                                "size": 1024, "view": "relief"})
    layout = lm.Layout(subject.frame, request["long_px"], request["text_scale"])
    scene, info = lm.build_scene(subject, layout, request)
    names = dict(scene.layers)
    assert names["roads"] and names["borders"] and info["names"] > 0
    # A window of it places the same names, moved to its own corner.
    plate = next(p for p in ra.series(record, "Kerrow Fells") if p["kind"] == "town")
    part = ra.RegionWindow(str(world), rid, "standard", plate["window"])
    assert part.labels()["origin"] == (plate["window"][0], plate["window"][2])
    small = lm.Layout(part.frame, 1024, 1.0)
    whole = lm.Layout(subject.frame, round(1024 * max(subject.frame.w, subject.frame.h)
                                           / max(part.frame.w, part.frame.h)), 1.0)
    shown, _zoom = lm.export_labels(part.labels()["placed"], part.labels()["shape"], small,
                                    origin=part.labels()["origin"])
    every, _zoom = lm.export_labels(placed["placed"], placed["shape"], whole)
    assert shown
    at = {row["id"]: row["boxes"][0] for row in every}
    for row in shown:
        x0, y0 = row["boxes"][0][:2]
        wx0, wy0 = at[row["id"]][:2]
        assert abs((wx0 - plate["window"][2] * small.scale) - x0) < 2
        assert abs((wy0 - plate["window"][0] * small.scale) - y0) < 2


# ---------------------------------------------------------------------------
# Focus, the gazetteer and Write
# ---------------------------------------------------------------------------

def test_a_division_focus_sums_up_its_ground_and_people(settled):  # noqa: F811
    world, rid, record, _before = settled
    division = record["divisions"][0]
    focus = rgz.focus(str(world), rid, division["id"])
    assert focus["subject"]["id"] == division["id"] and focus["area_km2"] == division["area_km2"]
    assert focus["climate"]["temp_annual_c"] is not None and focus["climate"]["precip_mm"] > 0
    assert focus["ground"]["height_m"]["max"] >= focus["ground"]["height_m"]["min"]
    held = [p for p in record["places"] if p.get("division") == division["id"]]
    assert sum(focus["peoples"]["places_by_class"].values()) == len(held)
    assert focus["peoples"]["population"] == sum(p["population"] for p in held)
    x0, y0, x1, y1 = focus["frame"]["bbox"]
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    with pytest.raises(rgz.FeatureNotFound):
        rgz.focus(str(world), rid, "rd-nowhere")


def test_the_gazetteer_lists_and_opens_a_region_worlds_places(settled):  # noqa: F811
    from world import gazetteer as gz
    world, rid, record, _before = settled
    plain = gz.build_gazetteer_index(str(world))
    assert not any(row["kind"].startswith("region") for row in plain["entries"])
    _region_world(world, rid)
    index = gz.build_gazetteer_index(str(world))
    places = [row for row in index["entries"] if row["kind"] == "regionplaces"]
    divisions = [row for row in index["entries"] if row["kind"] == "regiondivisions"]
    assert len(places) == len(record["places"]) and len(divisions) == len(record["divisions"])
    village = next(p for p in record["places"] if p["class"] == "village")
    found = gz.search_gazetteer(index, village["name"])["entries"]
    assert found[0]["id"] == f"regionplaces:{village['id']}"
    assert found[0]["kind_label"] == "Village" and found[0]["lat"] is not None
    assert gz.find_gazetteer_id(str(world), village["name"]) == f"regionplaces:{village['id']}"

    dossier = gz.build_gazetteer_entry(str(world), f"regionplaces:{village['id']}")
    assert dossier["name"] == village["name"] and dossier["region_map"] == f"{rid}:standard"
    facts = {f["label"]: f["value"] for s in dossier["sections"] for f in s.get("facts") or []}
    assert facts["Kind"] == "Village" and facts["People"].startswith("about")
    assert any(s["id"] == "story" for s in dossier["sections"]) and dossier["neighbours"]
    assert all(n["id"].startswith("regionplaces:") for n in dossier["neighbours"])
    division = gz.build_gazetteer_entry(str(world), f"regiondivisions:{record['divisions'][0]['id']}")
    assert division["kind_label"] == record["term"].title()
    assert any(r["id"].startswith("regionplaces:") for r in division["related"])
    with pytest.raises(KeyError):
        gz.build_gazetteer_entry(str(world), "regionplaces:rv999999")


def test_a_scene_starts_at_a_region_place(settled):  # noqa: F811
    from world.manuscript.handoff import review_scene_start, start_scene
    world, rid, record, _before = settled
    _region_world(world, rid)
    village = next(p for p in record["places"] if p["class"] == "village")
    review = review_scene_start(str(world), f"regionplaces:{village['id']}")
    assert review["place"]["name"] == village["name"]
    made = start_scene(str(world), {"place_id": review["place"]["id"],
                                    "place_fingerprint": review["place_fingerprint"],
                                    "book": "Fells", "chapter": "Arrival", "new_book": True,
                                    "new_chapter": True, "details": {}})
    text = json.dumps(made)
    assert village["name"] in text and f"regionplaces:{village['id']}" in text
