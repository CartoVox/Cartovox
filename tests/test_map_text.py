"""Names read off an imported map picture (world/map_text.py).

Everything a text reader does not decide is tested here with a fake reader
over pictures drawn from scratch (tests/map_text_fixtures.py): merging the
passes, grouping words into names, joining spaced capitals, finding town
dots, choosing a kind from the ground, carrying a position through the
importer's crops and turns, and the accepted names reaching the recipe as
towns and labels. A real reader, where this machine has one, is exercised
at the end and skipped elsewhere.
"""

from __future__ import annotations

import io
import json
import math
import shutil

import numpy as np
import pytest
from PIL import Image

from map_text_fixtures import score, synthetic_map
from world import map_text
from world.map_text import Engine, Ground, Word


def _box(text, left, top, width, height, confidence=0.95, turn=0.0):
    return Word(text, confidence, [(left, top), (left + width, top),
                                   (left + width, top + height), (left, top + height)], turn)


def _sloped(text, cx, cy, width, height, degrees, confidence=0.95):
    """A word centred at (cx, cy) whose baseline slopes by ``degrees``."""
    a = math.radians(degrees)
    u = np.array([math.cos(a), math.sin(a)])
    n = np.array([-math.sin(a), math.cos(a)])
    c = np.array([cx, cy])
    corners = [c - u * width / 2 - n * height / 2, c + u * width / 2 - n * height / 2,
               c + u * width / 2 + n * height / 2, c - u * width / 2 + n * height / 2]
    return Word(text, confidence, [tuple(p) for p in corners])


class FakeEngine(Engine):
    """Returns fixed words, in the coordinates of whatever it is shown."""

    id = "fake"
    label = "Fake reader"

    def __init__(self, words):
        self.words = words
        self.calls = 0

    def available(self):
        return True, "ready"

    def read(self, image):
        self.calls += 1
        return [Word(w.text, w.confidence, list(w.quad)) for w in self.words]


# ---------------------------------------------------------------------------
# Reading and merging
# ---------------------------------------------------------------------------

def test_tesseract_tsv_keeps_word_rows_with_boxes_and_confidence():
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "1\t1\t0\t0\t0\t0\t0\t0\t800\t300\t-1\t\n"
           "5\t1\t1\t1\t1\t1\t40\t50\t120\t30\t96.5\tAldmere\n"
           "5\t1\t1\t1\t1\t2\t10\t10\t5\t5\t-1\t \n")
    words = map_text.parse_tesseract_tsv(tsv)
    assert [w.text for w in words] == ["Aldmere"]
    assert words[0].confidence == pytest.approx(0.965)
    assert words[0].bounds() == (40, 50, 160, 80)


def test_tokens_lose_dot_punctuation_and_glyphs_are_not_words():
    assert map_text.clean_token("@Aldmere,") == "Aldmere"
    assert map_text.plausible("Aldmere")
    assert not map_text.plausible("^^")
    assert not map_text.plausible("1234")


def test_a_cleaned_token_gives_up_the_dot_its_box_covered():
    quad = [(0, 0), (80, 0), (80, 10), (0, 10)]
    trimmed = map_text._trim_quad(quad, "@Aldmere", "Aldmere")
    assert trimmed[0][0] == pytest.approx(10.0)
    assert trimmed[1][0] == pytest.approx(80.0)


def test_overlapping_readings_keep_one_word_and_prefer_the_whole_one():
    whole = _box("Brindlemoor", 100, 100, 220, 30, 0.9)
    cut = _box("Brindle", 100, 100, 140, 30, 0.95)
    elsewhere = _box("Karthos", 600, 100, 140, 30, 0.9)
    kept = map_text.merge_words([cut, whole, elsewhere])
    assert sorted(w.text for w in kept) == ["Brindlemoor", "Karthos"]


def test_a_level_box_around_a_vertical_word_is_not_a_level_reading():
    letters = np.zeros((200, 200), dtype=bool)
    letters[20:180, 95:105] = True           # ink running down the page
    upright = _box("Gulf", 80, 20, 40, 160)  # boxed as if read level
    assert not map_text._slope_agrees(upright, letters)
    turned = _sloped("Gulf", 100, 100, 160, 30, 90)
    assert map_text._slope_agrees(turned, letters)


def test_read_words_maps_turned_passes_back_onto_the_picture():
    picture = Image.new("RGB", (400, 200), "white")

    class Centre(Engine):
        lettering_only = False

        def read(self, image):
            # One word at the middle of whatever it is shown.
            w, h = image.size
            return [_box("Middle", w / 2 - 40, h / 2 - 10, 80, 20)]

    words, report = map_text.read_words(picture, Centre(), turns=(0, 180))
    assert report["passes"] == 2
    # Both passes found the same place, the picture's centre, and the turned
    # reading was mapped back onto the upright one.
    assert len(words) == 1
    centre = words[0].centre
    assert centre[0] == pytest.approx(200, abs=2) and centre[1] == pytest.approx(100, abs=2)


# ---------------------------------------------------------------------------
# Grouping
# ---------------------------------------------------------------------------

def test_words_on_one_baseline_become_one_name_and_neighbours_do_not():
    words = [_box("Gulf", 100, 100, 80, 30), _box("of", 195, 102, 36, 28),
             _box("Tern", 245, 100, 80, 30), _box("Aldmere", 100, 300, 140, 30)]
    labels = map_text.group_words(words)
    assert sorted(label.text() for label in labels) == ["Aldmere", "Gulf of Tern"]


def test_spaced_capitals_are_joined_back_into_words():
    letters, x = [], 100
    for word in ("SEA", "OF", "STORMS"):
        for ch in word:
            letters.append(_box(ch, x, 100, 30, 40))
            x += 55
        x += 60
    labels = map_text.group_words(letters)
    assert [label.text() for label in labels] == ["Sea of Storms"]
    assert labels[0].capitals


def test_a_name_bent_along_an_arc_stays_one_name():
    words, cx, cy, radius = [], 500, 900, 600
    for text, degrees in (("The", -100), ("Sunless", -90), ("Sea", -80)):
        a = math.radians(degrees)
        words.append(_sloped(text, cx + radius * math.cos(a), cy + radius * math.sin(a),
                             22 * len(text), 40, degrees + 90))
    labels = map_text.group_words(words)
    assert [label.text() for label in labels] == ["The Sunless Sea"]


def test_two_centred_lines_of_one_size_are_stacked_into_one_name():
    words = [_box("Kingdom", 200, 100, 160, 40), _box("of", 200, 150, 40, 40),
             _box("Vael", 250, 150, 100, 40)]
    labels = map_text.group_words(words)
    assert [label.text() for label in labels] == ["Kingdom of Vael"]
    assert labels[0].lines == 2


def test_a_stray_capital_fragment_is_trimmed_off_a_mixed_case_name():
    words = [_box("NV", 40, 100, 40, 30, 0.9), _box("The", 95, 100, 60, 30),
             _box("Ashen", 165, 100, 100, 30), _box("Peaks", 275, 100, 100, 30)]
    labels = map_text.group_words(words)
    assert [label.text() for label in labels] == ["The Ashen Peaks"]


def test_short_hatching_fragments_never_reach_the_review():
    junk = map_text.Label([_box("AS", 0, 0, 40, 30, 0.7), _box("nen", 50, 0, 60, 30, 0.7)], [5])
    name = map_text.Label([_box("Isle", 0, 0, 60, 30, 0.9), _box("of", 70, 0, 30, 30, 0.9),
                           _box("Ys", 110, 0, 30, 30, 0.9)], [5, 5])
    assert not map_text.worth_reviewing(junk)
    assert map_text.worth_reviewing(name)


# ---------------------------------------------------------------------------
# Marks and kinds
# ---------------------------------------------------------------------------

def test_town_dots_are_found_on_a_drawn_map():
    image, truth, _land = synthetic_map()
    marks = map_text.find_marks(image)
    width, height = image.size
    for town in (row for row in truth if row["kind"] == "settlement"):
        ax, ay = town["anchor"][0] * width, town["anchor"][1] * height
        assert min(math.hypot(m["x"] - ax, m["y"] - ay) for m in marks) < 3, town["text"]


def _ground(water_left_of=None, high_above=None):
    return Ground(
        water=lambda x, y: (x < water_left_of) if water_left_of is not None else False,
        high=lambda x, y: (y < high_above) if high_above is not None else None)


def test_kinds_follow_where_a_name_is_written():
    width, height = 1000, 1000
    labels = [
        map_text.Label([_box("Mournwater", 50, 500, 200, 30)]),     # over water
        map_text.Label([_box("Aldmere", 620, 600, 120, 30)]),        # beside a dot
        map_text.Label([_box("Karag", 620, 100, 100, 30), _box("Dun", 730, 100, 60, 30)], [10]),
        map_text.Label([_box("VAELMARK", 550, 800, 300, 48)]),       # large capitals
        map_text.Label([_box("Whisperwold", 550, 400, 200, 38)]),    # larger, mixed case
        map_text.Label([_box("Ormund", 550, 300, 110, 30)]),         # small, no dot
        map_text.Label([_box("Gulf", 700, 900, 60, 30), _box("of", 765, 900, 30, 30),
                        _box("Tern", 800, 900, 60, 30)], [5, 5]),    # a telling word
    ]
    marks = [{"x": 605, "y": 615, "size": 14}]
    rows = map_text.classify_labels(labels, _ground(water_left_of=0.3, high_above=0.2), marks,
                             width, height)
    kinds = {row["text"]: row["kind"] for row in rows}
    assert kinds == {"Mournwater": "sea", "Aldmere": "settlement", "Karag Dun": "mountain",
                     "Vaelmark": "realm", "Whisperwold": "region", "Ormund": "other",
                     "Gulf of Tern": "sea"}
    town = next(row for row in rows if row["text"] == "Aldmere")
    # A town is placed on its dot, not on its lettering.
    assert (town["x"], town["y"]) == (pytest.approx(0.605), pytest.approx(0.615))
    assert all(row["status"] == "pending" and row["kind_reason"] for row in rows)


def test_a_name_laid_along_an_inland_line_is_a_river():
    lines = np.zeros((400, 400), dtype=bool)
    for x in range(100, 300):
        lines[200 + (x - 100) // 4, x] = True       # a stroke sloping ~14 degrees
    label = map_text.Label([_sloped("Idris", 200, 235, 90, 20, 14)])
    rows = map_text.classify_labels([label], _ground(), [], 400, 400, lines=(lines, 1.0))
    assert rows[0]["kind"] == "river"


# ---------------------------------------------------------------------------
# From the picture to the sheet
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("operations", [
    [],
    [{"op": "crop", "top": 10, "left": 20, "bottom": 90, "right": 150}],
    [{"op": "rotate", "quarter_turns": 1}],
    [{"op": "rotate", "quarter_turns": 3}, {"op": "flip", "axis": "horizontal"}],
    [{"op": "flip", "axis": "vertical"}, {"op": "roll", "columns": 37}],
    [{"op": "crop", "top": 5, "left": 5, "bottom": 95, "right": 190},
     {"op": "rotate", "quarter_turns": 2}, {"op": "roll", "columns": -11}],
])
def test_a_picture_point_follows_the_importers_own_cleanup(operations):
    from world.import_workshop import apply_operations
    field = np.zeros((100, 200))
    row, col = 42, 133
    field[row, col] = 1.0
    cleaned = apply_operations({"field": field, "rgb": None, "alpha": None}, operations)
    out = np.asarray(cleaned["field"])
    want_r, want_c = np.argwhere(out == 1.0)[0]
    point = map_text.sheet_point((col + 0.5) / 200, (row + 0.5) / 100, None,
                                 [100, 200], [100, 200], operations)
    assert point is not None
    got_c, got_r = point[0] * out.shape[1], point[1] * out.shape[0]
    assert abs(got_c - (want_c + 0.5)) < 1.01 and abs(got_r - (want_r + 0.5)) < 1.01


def test_the_frame_crop_moves_a_point_and_cropped_ground_drops_it():
    frame = {"applied": True, "bounds": [100, 50, 900, 450]}
    assert map_text.sheet_point(0.5, 0.5, frame, [500, 1000], [400, 800]) == \
        (pytest.approx(0.5), pytest.approx(0.5))
    assert map_text.sheet_point(0.02, 0.5, frame, [500, 1000], [400, 800]) is None
    assert map_text.sheet_point(0.02, 0.5, {**frame, "applied": False},
                                [500, 1000], [400, 800]) == (0.02, 0.5)


def test_accepted_names_become_towns_and_labels_in_sheet_degrees():
    accepted = [
        {"text": "Aldmere", "kind": "settlement", "x": 0.25, "y": 0.5},
        {"text": "aldmere", "kind": "settlement", "x": 0.26, "y": 0.5},   # read twice
        {"text": "The Sunless Sea", "kind": "sea", "x": 0.5, "y": 0.75},
        {"text": "Vaelmark", "kind": "realm", "x": 0.75, "y": 0.25},
        {"text": "  ", "kind": "sea", "x": 0.1, "y": 0.1},
        {"text": "Off the edge", "kind": "other", "x": 1.5, "y": 0.1},
    ]
    geometry = map_text.sheet_geometry(accepted, frame=None, shape=[100, 200],
                                       working_shape=[100, 200])
    assert geometry["cities"] == [{"name": "Aldmere", "kind": "town", "realm": "",
                                   "lon": -90.0, "lat": 0.0}]
    assert [(row["text"], row["kind"], row["map_kind"]) for row in geometry["labels"]] == [
        ("The Sunless Sea", "water", "sea"), ("Vaelmark", "region", "realm")]
    assert geometry["labels"][0]["lat"] == pytest.approx(-45.0)


def _png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_read_labels_classifies_a_drawn_map_with_a_fake_reader(monkeypatch):
    """Everything but the reading, on a real picture through the importer's
    own land: towns seated on their dots, a sea over water, a realm."""
    image, truth, _land = synthetic_map(plain=True)
    width, height = image.size
    words = []
    for row in truth:
        cx, cy = row["centre"][0] * width, row["centre"][1] * height
        if row["kind"] == "settlement":
            words.append(_box(row["text"], cx - 7 * len(row["text"]), cy - 12,
                              14 * len(row["text"]), 24))
        elif row["text"] in ("Mournwater", "Vaelmark", "Sareth"):
            size = 40 if row["kind"] == "realm" else 30
            text = row["text"].upper() if row["kind"] == "realm" else row["text"]
            words.append(_box(text, cx - 0.4 * size * len(text), cy - size / 2,
                              0.8 * size * len(text), size))
    monkeypatch.setattr(map_text, "TILE", 10_000)
    engine = FakeEngine(words)
    result = map_text.read_labels(_png(image), "map.png", engine=engine, turns=(0,))
    assert result["available"] and engine.calls == 1
    by_text = {row["text"]: row for row in result["labels"]}
    for row in truth:
        if row["kind"] == "settlement":
            got = by_text[row["text"]]
            assert got["kind"] == "settlement", row["text"]
            assert math.hypot((got["x"] - row["anchor"][0]) * width,
                              (got["y"] - row["anchor"][1]) * height) < 3
    assert by_text["Mournwater"]["kind"] == "sea"
    assert by_text["Vaelmark"]["kind"] == "realm"
    assert by_text["Sareth"]["kind"] == "realm"
    assert [row["id"] for row in result["labels"]] == [
        f"L{i}" for i in range(1, len(result["labels"]) + 1)]


def test_without_a_reader_the_answer_says_how_to_get_one(monkeypatch):
    class Missing(Engine):
        def available(self):
            return False, "not here"
    monkeypatch.setattr(map_text, "engines", lambda: [Missing()])
    found = map_text.status(refresh=True)
    try:
        assert not found["available"] and found["engine"] is None
        assert "No text reader is available" in found["note"]
        assert found["how_to_enable"] in found["note"]
        result = map_text.read_labels(b"", "map.png")
        assert result["available"] is False and result["labels"] == []
    finally:
        monkeypatch.undo()
        map_text.status(refresh=True)


# ---------------------------------------------------------------------------
# Into the world
# ---------------------------------------------------------------------------

def test_prepare_generation_places_accepted_names_and_is_silent_without_them():
    from world.import_workshop import prepare_generation
    image, _truth, _land = synthetic_map()
    # The names are fractions of the picture, so a small copy places them
    # the same and prepares in a fraction of the time.
    data = _png(image.resize((600, 300)))
    accepted = [{"text": "Aldmere", "kind": "settlement", "x": 0.18, "y": 0.40},
                {"text": "The Sunless Sea", "kind": "sea", "x": 0.47, "y": 0.84}]
    plain = prepare_generation(data, "map.png")
    named = prepare_generation(data, "map.png", map_labels=accepted)
    assert "map_labels" not in plain["report"]
    assert plain["data"] == named["data"]
    names = named["report"]["map_labels"]
    assert names["city_count"] == 1 and names["label_count"] == 1
    assert names["cities"][0]["name"] == "Aldmere"
    preserved = [row["what"] for row in named["report"]["import_report"]["preserved"]]
    assert "Names read off the map" in preserved
    # Placed as a region, the names move with the sheet.
    placed = prepare_generation(data, "map.png", map_labels=accepted, complete_world=True,
                                coverage_fraction=0.4)
    town = placed["report"]["map_labels"]["cities"][0]
    source = placed["report"]["map_labels"]["source_geometry"]["cities"][0]
    assert (town["lon"], town["lat"]) != (source["lon"], source["lat"])
    assert -180 <= town["lon"] <= 180 and -90 <= town["lat"] <= 90


def test_towns_read_off_the_map_are_placed_like_drawn_ones(tmp_path):
    from world.drawn_rivers import city_sites_from_recipe, drawn_cities_from_recipe
    recipe = {
        "drawn_canvas": {"cities": [{"name": "Aldmere", "kind": "town", "lon": 1, "lat": 2}]},
        "map_labels": {"cities": [{"name": "aldmere", "kind": "town", "lon": 5, "lat": 5},
                                  {"name": "Karthos", "kind": "town", "lon": 10, "lat": 20}],
                       "labels": [{"text": "The Sunless Sea", "kind": "water",
                                   "map_kind": "sea", "lon": 0, "lat": -30}]},
    }
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe))
    assert [c["name"] for c in drawn_cities_from_recipe(str(tmp_path))] == ["Aldmere", "Karthos"]
    assert city_sites_from_recipe(str(tmp_path))["karthos"] == (20.0, 10.0)
    names = map_text.recipe_names(recipe)
    assert names["labels"][0]["map_kind"] == "sea"


def test_a_recipe_without_read_names_places_exactly_what_it_did(tmp_path):
    from world.drawn_rivers import drawn_cities_from_recipe
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(
        {"drawn_canvas": {"cities": [{"name": "Aldmere", "lon": 1, "lat": 2}]}}))
    assert drawn_cities_from_recipe(str(tmp_path)) == [
        {"name": "Aldmere", "kind": "town", "realm": "", "lon": 1.0, "lat": 2.0}]


def test_world_recipes_carry_the_accepted_names():
    from world.world_recipe import normalise_recipe
    image, _truth, _land = synthetic_map()
    import base64
    data_url = "data:image/png;base64," + base64.b64encode(_png(image)).decode()
    raw = {"kind": "cartovox-world-recipe", "schema_version": 1, "preset": "balanced",
           "terrain_import": {"name": "map.png", "data_url": data_url, "interpretation": {
               "kind": "colour-map", "map_labels": [
                   {"text": "Aldmere", "kind": "settlement", "x": 0.18, "y": 0.4},
                   {"text": "", "kind": "sea", "x": 0.5, "y": 0.5}]}}}
    result = normalise_recipe(raw)
    names = result["recipe"]["terrain_import"]["interpretation"]["map_labels"]
    assert names == [{"text": "Aldmere", "kind": "settlement", "x": 0.18, "y": 0.4}]


def test_the_labels_route_reads_with_the_engine_it_is_given(monkeypatch):
    import base64
    from studio_routes.actions import post_import_workshop_labels
    image, _truth, _land = synthetic_map()
    monkeypatch.setattr(map_text, "pick_engine", lambda preferred="": FakeEngine(
        [_box("Aldmere", 450, 470, 100, 24)]))
    monkeypatch.setattr(map_text, "TILE", 10_000)
    monkeypatch.setattr(map_text, "DEFAULT_TURNS", (0,))
    body = {"data_url": "data:image/png;base64," + base64.b64encode(_png(image)).decode(),
            "filename": "map.png"}
    response = post_import_workshop_labels(body, {}, {"worlds_root": lambda: "/tmp"})
    payload = response.body
    assert payload["available"] is True
    assert [row["text"] for row in payload["labels"]] == ["Aldmere"]
    empty = post_import_workshop_labels({}, {}, {"worlds_root": lambda: "/tmp"})
    assert empty.status == 400


# ---------------------------------------------------------------------------
# A real reader, where this machine has one
# ---------------------------------------------------------------------------

def _engine_or_skip(engine_id):
    engine = map_text.pick_engine(engine_id)
    if engine is None:
        pytest.skip(f"no {engine_id} text reader on this machine")
    return engine


@pytest.mark.parametrize("engine_id", ["tesseract", "vision", "windows"])
def test_a_real_reader_reads_the_synthetic_map(engine_id):
    engine = _engine_or_skip(engine_id)
    image, truth, _land = synthetic_map()
    result = map_text.read_labels(_png(image), "map.png", engine=engine)
    measured = score(result["labels"], truth)
    # Measured 14/14 exact with both Tesseract 5.5 and Vision on macOS 27;
    # the floor leaves room for other versions of either.
    assert measured["found"] >= 12, measured["rows"]
    assert measured["exact"] >= 10, measured["rows"]
    assert measured["kind_right"] >= 10, measured["rows"]
    assert measured["extra"] <= 3, [row["text"] for row in result["labels"]]


# ---------------------------------------------------------------------------
# Pictures too large to open, and the Windows and Tesseract plumbing
# ---------------------------------------------------------------------------

def _png_header(width, height):
    """A PNG that says it is ``width`` x ``height``; Pillow reads only this far."""
    import struct
    import zlib

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IEND", b""))


def test_a_picture_pillow_calls_a_bomb_is_refused_like_any_too_large_one(monkeypatch):
    import base64
    from studio_routes.actions import post_import_workshop_labels
    # 1.6 gigapixels: past Pillow's own ~179 MP refusal and the 537 MP that
    # banded reading allows (world/import_picture.py), refused from the header.
    bomb = _png_header(40_000, 40_000)
    with pytest.raises(ValueError, match="too many pixels"):
        map_text.open_picture(bomb)
    monkeypatch.setattr(map_text, "pick_engine", lambda preferred="": FakeEngine([]))
    body = {"data_url": "data:image/png;base64," + base64.b64encode(bomb).decode(),
            "filename": "huge.png"}
    response = post_import_workshop_labels(body, {}, {"worlds_root": lambda: "/tmp"})
    assert response.status == 400
    assert "too many pixels" in response.body["error"]


def _fake_winrt(monkeypatch, with_collections=True):
    import sys
    import types

    class Rect:
        x, y, width, height = 10.0, 20.0, 60.0, 12.0

    class Result:
        lines = [types.SimpleNamespace(words=[types.SimpleNamespace(text="Aldmere", bounding_rect=Rect())])]

    class Recogniser:
        async def recognize_async(self, _bitmap):
            return Result()

    class OcrEngine:
        available_recognizer_languages = []

        @staticmethod
        def try_create_from_user_profile_languages():
            return Recogniser()

    class Decoder:
        @staticmethod
        async def create_async(_stream):
            return Decoder()

        async def get_software_bitmap_async(self):
            return object()

    class Stream:
        def seek(self, _at):
            pass

    class Writer:
        def __init__(self, _stream):
            pass

        def write_bytes(self, _data):
            pass

        async def store_async(self):
            return None

    modules = {
        "winrt": {}, "winrt.windows": {}, "winrt.windows.graphics": {},
        "winrt.windows.graphics.imaging": {"BitmapDecoder": Decoder},
        "winrt.windows.media": {}, "winrt.windows.media.ocr": {"OcrEngine": OcrEngine},
        "winrt.windows.storage": {},
        "winrt.windows.storage.streams": {"DataWriter": Writer, "InMemoryRandomAccessStream": Stream},
        "winrt.windows.foundation": {},
    }
    if with_collections:
        modules["winrt.windows.foundation.collections"] = {}
    for name, attributes in modules.items():
        module = types.ModuleType(name)
        module.__path__ = []
        module.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, module)
    if not with_collections:
        # A real import would search for it; make sure it is not found here.
        monkeypatch.setitem(sys.modules, "winrt.windows.foundation.collections", None)


def test_windows_ocr_without_the_collections_package_says_not_installed(monkeypatch):
    import sys
    _fake_winrt(monkeypatch, with_collections=False)
    monkeypatch.setattr(sys, "platform", "win32")
    ready, why = map_text.WindowsEngine().available()
    assert not ready and "not installed" in why
    _fake_winrt(monkeypatch, with_collections=True)
    assert map_text.WindowsEngine().available() == (True, "ready")


def test_windows_ocr_closes_the_event_loop_it_opens(monkeypatch):
    import asyncio
    _fake_winrt(monkeypatch)
    opened = []
    real = asyncio.new_event_loop

    def tracked():
        loop = real()
        opened.append(loop)
        return loop
    monkeypatch.setattr(asyncio, "new_event_loop", tracked)
    words = map_text.WindowsEngine().read(Image.new("RGB", (80, 40), "white"))
    assert [word.text for word in words] == ["Aldmere"]
    assert len(opened) == 1 and opened[0].is_closed()



def test_windows_ocr_reads_even_when_the_caller_runs_an_event_loop(monkeypatch):
    import asyncio
    _fake_winrt(monkeypatch)

    import threading

    async def caller():
        # A synchronous read from inside a running loop: run_until_complete
        # on this thread would refuse ("another loop is running").
        return map_text.WindowsEngine().read(Image.new("RGB", (80, 40), "white"))
    # The caller's loop runs on a thread of its own, so the test does not
    # depend on whether an earlier test left this thread's loop marked running.
    found = {}
    worker = threading.Thread(target=lambda: found.update(words=asyncio.run(caller())))
    worker.start()
    worker.join()
    assert [word.text for word in found["words"]] == ["Aldmere"]

def test_tesseract_installed_just_for_this_user_is_found(monkeypatch, tmp_path):
    program = tmp_path / "Programs" / "Tesseract-OCR" / "tesseract.exe"
    program.parent.mkdir(parents=True)
    program.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(map_text.shutil, "which", lambda _name: None)
    monkeypatch.setattr(map_text, "TESSERACT_PLACES", ())
    assert map_text.TesseractEngine().program() == str(program)
    monkeypatch.delenv("LOCALAPPDATA")
    assert map_text.TesseractEngine().program() is None
