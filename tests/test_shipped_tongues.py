"""Shipped tongues: Enochian, added to a world in one click.

The data is built from public-domain primary text only
(assets/tongues/enochian-source.txt) by tools/build_shipped_tongues.py; the
words carry the source's own English, a part of speech only where the text
makes it plain, and a citation. The tongue says its words by its own rules,
lends its sound as a flavour, and reads whole in the Lexicon.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world import lexicon, shipped_tongues, tongue_voice  # noqa: E402
from world.manifest import load_world_brief, save_world_brief  # noqa: E402
from world.tongues import FLAVOURS, MAX_TONGUES, build_family, normalise_tongue, preview  # noqa: E402

DATA = ROOT / "assets" / "tongues" / "enochian.json"
SOURCE = ROOT / "assets" / "tongues" / "enochian-source.txt"


def _data():
    return json.loads(DATA.read_text(encoding="utf-8"))


def test_the_data_file_is_built_from_the_source_beside_it():
    sys.path.insert(0, str(ROOT / "tools"))
    import build_shipped_tongues
    assert build_shipped_tongues.main(["--check"]) == 0


def test_every_root_is_unique_glossed_and_cited():
    roots = _data()["roots"]
    forms = [row["form"] for row in roots]
    assert len(forms) == len(set(forms))
    assert 300 <= len(roots) <= 2000
    for row in roots:
        assert row["form"] == row["form"].lower() and re.fullmatch(r"[a-z]+", row["form"])
        assert row["meaning"].strip(), row
        assert row["cite"].strip(), row
        assert row["part"] in ("", *lexicon.PARTS), row


def test_the_source_editions_are_public_domain_and_cited():
    data = _data()
    source = data["source"]
    assert source["licence"].startswith("Public domain")
    assert any("Casaubon" in edition and "1659" in edition for edition in source["editions"])
    assert (ROOT / source["file"]).exists()
    header = SOURCE.read_text(encoding="utf-8").split("@key 1")[0]
    assert "Casaubon" in header and "Sloane MS 3191" in header
    # Only primary text: no modern compiled dictionary is a source.
    for modern in ("Laycock", "Vinci", "Schueler", "Tyson"):
        assert modern not in json.dumps(source) and modern not in header


def test_known_words_carry_dees_english():
    roots = {row["form"]: row for row in _data()["roots"]}
    assert roots["baeovib"]["meaning"] == "righteousness"
    assert roots["bag"]["meaning"] == "the 28th Aethyr"
    assert roots["madriax"]["meaning"] == "O you heavens"
    assert roots["od"]["part"] == "conjunction"
    assert roots["zacar"]["part"] == "verb"
    assert roots["baeovib"]["part"] == ""          # Dee's text does not say
    assert roots["labnixp"]["meaning"].startswith("a governor of the 28th Aethyr")
    assert roots["ceph"]["meaning"] == "the letter Z"
    assert len([r for r in roots.values() if r["cite"] == "Liber Scientiae"
                and r["meaning"].startswith("a governor")]) == 91


@pytest.mark.parametrize("word, said", [
    ("baeovib", "bay-O-vib"), ("bag", "BAG"), ("zacar", "ZA-kar"), ("ds", "DES"),
    ("zlida", "zod-LEE-da"), ("vorsg", "VOR-seg"), ("madriax", "ma-DREE-aks"), ("l", "EL"),
])
def test_words_are_said_by_the_golden_dawn_convention(word, said):
    assert shipped_tongues.say(word)[0] == said


def test_every_word_has_ipa_the_voice_can_say():
    for row in _data()["roots"]:
        say, ipa = shipped_tongues.say(row["form"])
        assert say and ipa.startswith("/") and "ˈ" in ipa, row["form"]
    planned = tongue_voice.plan("Baeovib", ipa=shipped_tongues.say("baeovib")[1])
    assert planned["words"] and planned["segments"]


def test_the_flavour_is_learned_from_the_words():
    flavour = FLAVOURS["enochian"]
    assert flavour["fill_vowels"][0] == "a"
    words = {row["form"] for row in _data()["roots"]}
    for bank in ("prefixes", "stems", "suffixes"):
        rows = [line.split("|")[0] for line in flavour[bank].splitlines()]
        assert len(rows) >= 30 and set(rows) <= words


def test_a_shipped_tongue_names_in_its_own_sound_and_says_its_names():
    record = shipped_tongues.tongue_record("enochian")
    assert normalise_tongue(record)["shipped"] == "enochian"
    spec = build_family(record)
    assert spec["say"] == "enochian" and len(spec["stems"]) > 100
    made = preview(record, seed=4, count=10)["names"]
    assert len(made) >= 8
    for row in made:
        assert row["say"] and "-" in row["say"] or row["say"].isupper(), row


def _world(tmp_path, tongues=()):
    path = tmp_path / "world"
    path.mkdir()
    save_world_brief(str(path), {"schema_version": 1, "naming": {"tongues": list(tongues)}})
    return str(path)


def test_one_click_adds_the_tongue_and_its_whole_dictionary(tmp_path):
    path = _world(tmp_path)
    first = lexicon.add_shipped_tongue(path, "enochian")
    assert first == {"family": "tongue:enochian", "label": "Enochian",
                     "roots": len(_data()["roots"]), "added": True}
    assert lexicon.add_shipped_tongue(path, "enochian")["added"] is False
    assert len(load_world_brief(path)["naming"]["tongues"]) == 1
    view = lexicon.lexicon_view(path)
    family = next(row for row in view["families"] if row["id"] == "tongue:enochian")
    assert family["counts"]["roots"] == len(_data()["roots"])
    rows = {row["key"]: row for row in family["roots"]}
    assert rows["baeovib"]["say"] == "bay-O-vib" and rows["baeovib"]["part"] == ""
    assert rows["bagle"]["part"] == "conjunction" and rows["bagle"]["shipped"]["cite"]
    assert rows["caosgo"]["meaning"] == "of the earth"
    assert view["shipped"][0]["added"] is True
    # The author's own words still win: re-gloss one and it stays theirs.
    lexicon.edit(path, {"action": "meaning", "family": "tongue:enochian", "root": "bag",
                        "meaning": "the bag-shaped sky"})
    rows = {row["key"]: row for row in next(
        row for row in lexicon.lexicon_view(path)["families"]
        if row["id"] == "tongue:enochian")["roots"]}
    assert rows["bag"]["meaning"] == "the bag-shaped sky" and rows["bag"]["reglossed"]


def test_a_full_world_is_told_why(tmp_path):
    path = _world(tmp_path, [{"id": f"t{n}", "name": f"T{n}", "flavours": {"latin": 1}}
                             for n in range(MAX_TONGUES)])
    with pytest.raises(ValueError):
        lexicon.add_shipped_tongue(path, "enochian")
    with pytest.raises(KeyError):
        lexicon.add_shipped_tongue(path, "klingon")


def test_the_lexicon_route_adds_it_and_says_what_went_wrong(tmp_path):
    from studio_routes.world_mutations import patch_lexicon
    path = _world(tmp_path)
    answer = patch_lexicon("w", path, {"action": "shipped", "tongue": "enochian"}, {})
    assert answer.status == 200
    assert answer.body["shipped"]["family"] == "tongue:enochian"
    assert any(row["id"] == "tongue:enochian" for row in answer.body["lexicon"]["families"])
    missing = patch_lexicon("w", path, {"action": "shipped", "tongue": "nope"}, {})
    assert missing.status == 404


def test_create_offers_the_shipped_tongues():
    from studio_routes.create import get_tongue_flavours
    body = get_tongue_flavours().body
    assert [row["id"] for row in body["shipped"]] == ["enochian"]
    assert any(row["id"] == "enochian" for row in body["flavours"])
