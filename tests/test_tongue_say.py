"""Say it in a tongue: any English line word for word, in the tongue's order and script."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from world import names
from world import phrasebook as pb
from world import tongue_script as ts
from world import tongues as tg

STRAKISH = {"id": "strakish", "name": "Strakish", "flavours": {"norse": 2}, "word_order": "vso",
            "sounds": {"consonants": "k t str sh r l v n", "vowels": "a e i o ei", "syllables": "CV CVC"}}


def test_a_line_is_said_word_for_word_the_same_every_time_and_like_the_phrasebook():
    spec = names.FAMILIES["vahlen"]
    said = pb.gloss(spec, "vahlen", "The king of Ashford needs water.")
    assert said == pb.gloss(spec, "vahlen", "The king of Ashford needs water.")
    words = {row["english"]: row for row in said["words"]}
    # The small words go; a name inside the line stays as written.
    assert set(words) == {"king", "Ashford", "needs", "water"}
    assert words["Ashford"]["word"] == "Ashford" and words["Ashford"]["name"] is True
    # "water" is the phrasebook's own word for water, root or invented.
    book = {row["idea"]: row for row in pb.phrasebook(spec, "vahlen")["words"]}
    assert words["water"]["word"] == book["water"]["word"]
    assert said["line"][0].isupper() and said["line"].endswith(".")
    assert said["say"] and all(row.get("say") for row in said["words"] if not row["name"])
    with pytest.raises(ValueError):
        pb.gloss(spec, "vahlen", "   ")
    with pytest.raises(ValueError):
        pb.gloss(spec, "vahlen", "x" * (pb.MAX_SAY_CHARS + 1))


def test_the_tongue_s_word_order_moves_the_verb():
    spec = names.FAMILIES["vahlen"]
    order = {o: [row["idea"] for row in pb.gloss({**spec, "tongue": {"word_order": o}}, "vahlen",
                                                    "We guard the road")["words"]] for o in pb.WORD_ORDERS}
    assert order == {"SVO": ["we", "guard", "road"], "SOV": ["we", "road", "guard"],
                     "VSO": ["guard", "we", "road"]}
    # Without a verb the English order stays, and says so.
    assert pb.gloss(spec, "vahlen", "Old road, cold water")["ordered"] is False
    # An author's choice is kept on the tongue; any other is drawn from the key.
    assert tg.normalise_tongue(STRAKISH)["word_order"] == "VSO"
    assert "word_order" not in tg.normalise_tongue({**STRAKISH, "word_order": "OVS"})
    assert pb.word_order(spec, "vahlen") == pb.word_order(spec, "vahlen")
    assert pb.word_order(spec, "vahlen")[1] is False


def test_an_author_tongue_spells_invented_words_in_its_own_sounds():
    spec = tg.build_family(tg.normalise_tongue(STRAKISH))
    said = pb.gloss(spec, "tongue:strakish", "We swear an oath by the cold sea")
    assert said["word_order"] == "VSO" and said["order_chosen"] is True
    assert said["words"][0]["idea"] == "swear"
    letters = set("ktstrshrlvnaeio")
    assert all(set(row["word"]) <= letters for row in said["words"])


def test_the_line_is_written_in_the_script_as_svg_and_as_a_picture():
    spec = names.FAMILIES["vahlen"]
    svg = ts.line_svg(spec, "vahlen", "Fosel lebi", "King road")
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and len([n for n in root.iter() if n.tag.endswith("path")]) == 9
    assert "King road" in svg
    image = ts.line_png(spec, "vahlen", "Fosel lebi", "King road")
    assert image.size[0] >= 480 and image.getextrema() != ((246, 246), (239, 239), (223, 223))


def test_the_say_route_answers_a_spoken_tongue_and_saves_a_figure(tmp_path: Path):
    from studio_routes.world_manuscript_reads import get_tongue_figure, get_tongue_say
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"tongues": {
        "vahlen": {"label": "Vahlen", "hearth_names": ["Ostara"], "loans": []}}}}))
    said = get_tongue_say("w", str(tmp_path), {"tongue": ["vahlen"], "text": ["We need water"]}, {})
    assert said.status == 200 and said.body["label"] == "Vahlen" and said.body["line"]
    assert not (tmp_path / "renders").exists()
    figure = get_tongue_say("w", str(tmp_path), {"tongue": ["vahlen"], "text": ["We need water"],
                                                  "figure": ["1"]}, {})
    assert figure.status == 200 and figure.body["path"].startswith("renders/manuscript/figures/say-vahlen-")
    assert (tmp_path / figure.body["path"]).is_file()
    from world.manuscript.figures import is_figure_path
    assert is_figure_path(figure.body["path"])
    svg = get_tongue_figure("w", str(tmp_path), {"tongue": ["vahlen"], "kind": ["line"],
                                                 "text": ["We need water"]}, {})
    assert svg.content_type.startswith("image/svg+xml") and b"We need water" in svg.body
    assert get_tongue_say("w", str(tmp_path), {"tongue": ["shen"], "text": ["Hi"]}, {}).status == 404
    assert get_tongue_say("w", str(tmp_path), {"tongue": ["vahlen"], "text": [""]}, {}).status == 400
