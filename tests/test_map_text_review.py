"""D-4, the review's remaining asks (world/map_text.py).

Lettering beyond English: every reader can be asked for accented Latin,
Cyrillic or Chinese, Japanese and Korean where this computer has it, English
is read exactly as before, and a reader without the language says what to
install. Readings in scripts where one character is a syllable are judged by
what they carry, not by their letter count. A realm name accepted off the
map names the realm the world grows under it, and a finished world saved as
a recipe carries the names its author accepted.

The accented, Cyrillic and Chinese maps are `map_text_fixtures.NAME_SETS`,
the English map lettered again in the fantasy faces and in the Mac's own
faces for the scripts the bundled ones lack.
"""
from __future__ import annotations

import io
import json
import subprocess

import numpy as np
import pytest
from fontTools.ttLib import TTFont

from map_text_fixtures import (NAME_SETS, SET_LANGUAGES, bundled_fonts, score,
                               script_fonts, synthetic_map)
from test_map_text import FakeEngine, _box
from world import map_text


def _png(image):
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


# --- asking a reader for a language ----------------------------------------------

def test_tesseract_reads_english_as_before_and_other_lettering_with_its_data(monkeypatch, tmp_path):
    program = tmp_path / "tesseract"
    program.write_text("")
    calls = []

    def run(command, **_kwargs):
        calls.append(command)
        if "--list-langs" in command:
            return subprocess.CompletedProcess(command, 0, b'List of available languages in "x" (4):\neng\nfra\ndeu\nosd\n', b"")
        return subprocess.CompletedProcess(command, 0, b"level\tleft\ttop\twidth\theight\tconf\ttext\n", b"")

    monkeypatch.setattr(map_text.subprocess, "run", run)
    monkeypatch.setattr(map_text.TesseractEngine, "_installed", {})
    engine = map_text.TesseractEngine(str(program))
    assert engine.languages() == ["en", "latin"]
    engine.read(synthetic_map(width=200, height=100)[0])
    english = calls[-1]
    assert english[english.index("-l") + 1] == "eng"
    engine.reading("latin").read(synthetic_map(width=200, height=100)[0])
    latin = calls[-1]
    assert latin[latin.index("-l") + 1] == "fra+deu"
    with pytest.raises(ValueError, match="no data for Cyrillic.*brew install tesseract-lang"):
        engine.reading("cyrillic")
    with pytest.raises(ValueError, match="Unknown lettering"):
        engine.reading("klingon")


class FakeRequest:
    """Vision's request, recording what it was asked."""

    asked = []

    @classmethod
    def alloc(cls):
        return cls()

    def init(self):
        return self

    def setRecognitionLevel_(self, _level):
        pass

    def setUsesLanguageCorrection_(self, _on):
        pass

    def setRecognitionLanguages_(self, codes):
        FakeRequest.asked.append(list(codes))

    def supportedRecognitionLanguagesAndReturnError_(self, _error):
        return (["en-US", "fr-FR", "de-DE", "zh-Hans", "zh-Hant", "ja-JP", "ru-RU"], None)

    def results(self):
        return []


class FakeHandler:
    @classmethod
    def alloc(cls):
        return cls()

    def initWithData_options_(self, _data, _options):
        return self

    def performRequests_error_(self, _requests, _error):
        return True


class FakeData:
    @staticmethod
    def dataWithBytes_length_(data, _length):
        return data


class FakeDictionary:
    @staticmethod
    def dictionary():
        return {}


def test_vision_is_asked_for_a_language_only_when_one_is_chosen(monkeypatch):
    monkeypatch.setattr(map_text.VisionEngine, "_loaded", {
        "request": FakeRequest, "handler": FakeHandler, "NSData": FakeData,
        "NSDictionary": FakeDictionary})
    monkeypatch.setattr(map_text.VisionEngine, "_codes", None)
    FakeRequest.asked = []
    engine = map_text.VisionEngine()
    assert engine.languages() == ["en", "latin", "cyrillic", "zh-hans", "zh-hant", "ja"]
    image = synthetic_map(width=200, height=100)[0]
    engine.read(image)
    assert FakeRequest.asked == []                       # English: Vision's own default
    engine.reading("zh-hans").read(image)
    engine.reading("latin").read(image)
    assert FakeRequest.asked == [["zh-Hans"], ["fr-FR", "de-DE"]]
    with pytest.raises(ValueError, match="does not read Korean"):
        engine.reading("ko")


def test_status_offers_the_languages_of_the_reader_it_chose(monkeypatch):
    class Reader(FakeEngine):
        id = "tesseract"

        def supported_codes(self):
            return ("eng", "rus")

    monkeypatch.setattr(map_text, "engines", lambda: [Reader([])])
    found = map_text.status(refresh=True)
    map_text.status(refresh=True)
    offered = {row["id"]: row["available"] for row in found["languages"]}
    assert offered["en"] and offered["cyrillic"] and not offered["latin"]
    assert found["engines"][0]["languages"] == ["en", "cyrillic"]
    monkeypatch.undo()
    map_text.status(refresh=True)


def test_read_labels_reads_with_the_chosen_language_and_says_which(monkeypatch):
    monkeypatch.setattr(map_text, "TILE", 10_000)

    class Reader(FakeEngine):
        id = "tesseract"
        seen = []

        def supported_codes(self):
            return ("eng", "fra")

        def read(self, image):
            Reader.seen.append(self.codes())
            return super().read(image)

    image, _truth, _land = synthetic_map(names="accented")
    reader = Reader([_box("Brønnvik", 200, 1000, 150, 30)])
    result = map_text.read_labels(_png(image), "map.png", engine=reader, turns=(0,),
                                  language="latin")
    assert result["language"] == "latin" and Reader.seen == [("fra",)]
    # The letters a reader gave back are the name: nothing folds them to ASCII.
    assert [row["text"] for row in result["labels"]] == ["Brønnvik"]
    with pytest.raises(ValueError, match="no data for Chinese"):
        map_text.read_labels(_png(image), "map.png", engine=reader, language="zh-hans")


# --- judging readings in other scripts ------------------------------------------

def test_a_syllable_carries_more_than_a_letter():
    assert map_text.letter_weight("东海") == 5.0
    assert map_text.letter_weight("Brønnvik") == 8
    assert map_text.letter_weight("Кархос") == 6

    def label(*words):
        return map_text.Label(list(words), [4.0] * (len(words) - 1))

    # A two-character Chinese name reaches the review; two Latin capitals,
    # a mountain stroke read at full confidence, still do not.
    assert map_text.worth_reviewing(label(_box("东海", 0, 0, 60, 30, 0.9)))
    assert not map_text.worth_reviewing(label(_box("LL", 0, 0, 30, 30, 1.0)))
    assert map_text.worth_reviewing(label(_box("Кархос", 0, 0, 90, 30, 0.85)))


def test_capitals_in_other_scripts_are_shown_as_a_name():
    assert map_text._tidy_case("ROYAUME DE VAËL") == "Royaume de Vaël"
    assert map_text._tidy_case("КОРОЛЕВСТВО ВАЭЛЬ") == "Королевство Ваэль"
    assert map_text._tidy_case("瓦尔王国") == "瓦尔王国"


@pytest.mark.parametrize("names", sorted(NAME_SETS))
def test_every_name_set_is_drawn_in_faces_that_carry_its_letters(names):
    faces = script_fonts(names)
    if faces is None:
        pytest.skip(f"no face on this machine carries the {names} set")
    paths = set({**bundled_fonts(), **faces}.values()) if faces else set(bundled_fonts().values())
    towns, others = NAME_SETS[names]
    letters = {ch for name in towns + others for ch in name if not ch.isspace() and ch != "'"}
    # A face used for the set must have every letter, capitals included,
    # or the map would be lettered in missing-glyph boxes.
    wanted = letters | {ch.upper() for ch in letters}
    for path in (faces or {}).values() or paths:
        cmap = TTFont(path, fontNumber=0).getBestCmap()
        missing = sorted(ch for ch in wanted if ord(ch) not in cmap)
        assert not missing, (path, missing)
    image, truth, _land = synthetic_map(names=names)
    assert [row["text"] for row in truth][:6] == list(towns)
    assert len(truth) == 14 and image.size == (2400, 1200)


# --- a real reader, where this machine has one and the language -----------------

@pytest.mark.parametrize("names", sorted(NAME_SETS))
@pytest.mark.parametrize("engine_id", ["tesseract", "vision", "windows"])
def test_a_real_reader_reads_the_lettering_it_was_asked_for(engine_id, names):
    engine = map_text.pick_engine(engine_id)
    if engine is None:
        pytest.skip(f"no {engine_id} text reader on this machine")
    language = SET_LANGUAGES[names]
    if language not in engine.languages():
        pytest.skip(f"{engine_id} here cannot read {language}")
    if script_fonts(names) is None:
        pytest.skip(f"no face on this machine carries the {names} set")
    image, truth, _land = synthetic_map(names=names)
    result = map_text.read_labels(_png(image), "map.png", engine=engine, language=language)
    measured = score(result["labels"], truth)
    # The English map floors (12 found, 10 exact of 14) less two: decorative
    # accents and a second script are harder, and no reader was measured here.
    assert measured["found"] >= 10, measured["rows"]
    assert measured["exact"] >= 8, measured["rows"]


# --- a realm name read off the map names its realm -------------------------------

def _world_with_names(tmp_path, labels, choices=None):
    recipe = {"map_labels": {"source": "map_text", "labels": labels, "cities": []}}
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe))
    if choices is not None:
        (tmp_path / "name_choices.json").write_text(json.dumps(choices))
    return str(tmp_path)


def _realms():
    """Two realms on a 36 x 72 world: 0 in the west, 1 in the east, sea between."""
    grid = np.full((36, 72), -1, dtype=np.int16)
    grid[8:28, 6:30] = 0
    grid[8:28, 42:66] = 1
    return grid


def test_an_accepted_realm_name_names_the_realm_grown_under_it(tmp_path):
    world = _world_with_names(tmp_path, [
        {"text": "Kingdom of Vael", "kind": "region", "map_kind": "realm", "lon": 90.0, "lat": 10.0},
        {"text": "Mistholm", "kind": "region", "map_kind": "region", "lon": -90.0, "lat": 10.0},
        # Written over a lake inside the western realm: the ground round it answers.
        {"text": "Sareth", "kind": "region", "map_kind": "realm", "lon": -140.0, "lat": 51.0},
        {"text": "Drowned Crown", "kind": "region", "map_kind": "realm", "lon": 0.0, "lat": 0.0},
    ])
    grid = _realms()
    grid[10, 11] = -1
    found = map_text.lock_realm_names(world, grid)
    assert found["named"] == [{"key": "realms:C2", "name": "Kingdom of Vael"},
                              {"key": "realms:C1", "name": "Sareth"}]
    assert found["unplaced"] == ["Drowned Crown"]
    choices = json.loads((tmp_path / "name_choices.json").read_text())["entities"]
    assert choices["realms:C2"] == {"selected": "Kingdom of Vael", "name": "Kingdom of Vael",
                                    "kind": "realm", "source": "map_text", "locked": True}


def test_the_authors_own_realm_name_wins_and_a_rebuild_moves_the_name(tmp_path):
    world = _world_with_names(tmp_path, [
        {"text": "Kingdom of Vael", "kind": "region", "map_kind": "realm", "lon": 90.0, "lat": 10.0}],
        {"entities": {"realms:C2": {"selected": "Brask", "locked": True, "source": "author"},
                      "realms:C1": {"selected": "Old read", "source": "map_text", "locked": True}}})
    found = map_text.lock_realm_names(world, _realms())
    assert found["named"] == [] and found["taken"] == ["Kingdom of Vael"]
    choices = json.loads((tmp_path / "name_choices.json").read_text())["entities"]
    # The earlier build's lock no longer earned is taken back.
    assert set(choices) == {"realms:C2"} and choices["realms:C2"]["selected"] == "Brask"


def test_a_world_without_read_realm_names_leaves_its_choices_alone(tmp_path):
    world = _world_with_names(tmp_path, [
        {"text": "Mistholm", "kind": "region", "map_kind": "region", "lon": -90.0, "lat": 10.0}])
    assert map_text.lock_realm_names(world, _realms()) == {"named": [], "unplaced": [], "taken": []}
    assert not (tmp_path / "name_choices.json").exists()
    assert map_text.lock_realm_names(str(tmp_path / "nowhere"), None)["named"] == []


# --- the reviewed names travel with a finished world's recipe ---------------------

def test_a_finished_world_saved_as_a_recipe_carries_the_names_its_author_accepted(tmp_path):
    from world.import_workshop import prepare_generation
    from world.world_recipe import _terrain_from_world
    image, _truth, _land = synthetic_map()
    data = _png(image.resize((600, 300)))
    accepted = [{"text": "Aldmere", "kind": "settlement", "x": 0.18, "y": 0.40},
                {"text": "Kingdom of Vael", "kind": "realm", "x": 0.21, "y": 0.30}]
    report = prepare_generation(data, "map.png", map_labels=accepted)["report"]
    assert report["map_labels"]["accepted"] == accepted
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(report))
    (tmp_path / "source_map_original.png").write_bytes(data)
    terrain = _terrain_from_world(str(tmp_path), {}, [], embed=False)
    assert terrain["interpretation"]["map_labels"] == accepted
    # Only the prepared sheet left: the names were placed on a picture that is gone.
    (tmp_path / "source_map_original.png").unlink()
    (tmp_path / "source_heightfield.png").write_bytes(data)
    notes = []
    prepared = _terrain_from_world(str(tmp_path), {}, notes, embed=False)
    assert "map_labels" not in prepared["interpretation"]
    assert any("names read off the original picture" in note for note in notes)


def test_every_name_a_review_can_list_can_be_accepted():
    from world import map_text
    from world.drawn_rivers import MAX_CITIES, MAX_LABELS
    rows = [{"text": f"Name {k}", "kind": "settlement" if k % 2 else "region",
             "x": (k % 40) / 40, "y": (k // 40) / 40} for k in range(map_text.MAX_LABELS)]
    assert len(map_text.normalise_accepted(rows)) == map_text.MAX_LABELS
    assert map_text.MAX_ACCEPTED >= MAX_CITIES + MAX_LABELS
