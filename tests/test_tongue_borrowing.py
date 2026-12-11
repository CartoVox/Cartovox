"""A name said in another tongue's mouth (world/borrowing.py).

A worldbuilder with three tongues on one map asked what the Aelorians call
the Khorash kingdom of Gundzad. The dossier answered "Outsiders call it
Gundzad": one worn-down form for every neighbour, here the same word. A
tongue with no ``z`` does not say ``z``; one whose words all end in a vowel
gives a borrowed word one. Each tongue now says a name with its own sounds.
"""
from __future__ import annotations

from world.borrowing import adapt, borrowed_forms, profile, tokens
from world.names import FAMILIES


def _p(key):
    return profile(FAMILIES[key])


def test_a_profile_reads_what_a_tongue_can_say_from_its_own_roots():
    motu = _p("motu")
    assert motu["consonants"] >= {"m", "n", "ng", "wh", "r", "t", "k", "p", "h"}
    assert not motu["consonants"] & {"s", "l", "d", "b", "g", "z", "th"}
    assert motu["coda"] == 0 and motu["onset"] == 1 and not motu["finals"]
    vahlen = _p("vahlen")
    assert vahlen["onset"] >= 3 and vahlen["coda"] >= 2 and "k" in vahlen["finals"]


def test_digraphs_are_one_sound():
    assert tokens("zhargundbar") == ["zh", "a", "r", "g", "u", "n", "d", "b", "a", "r"]
    assert tokens("whenua") == ["wh", "e", "n", "u", "a"]


def test_an_open_syllable_tongue_breaks_clusters_and_ends_on_a_vowel():
    said = adapt("Skjoldheim", _p("motu"))
    # Every consonant has a vowel after it, and only Motu's letters are used.
    letters = tokens(said.lower(), ("ng", "wh"))
    vowels = set("aeiou")
    for here, after in zip(letters, letters[1:] + [""]):
        if here not in vowels:
            assert after in vowels, said
    assert set(letters) <= _p("motu")["consonants"] | vowels


def test_each_tongue_says_the_same_name_its_own_way():
    forms = {key: adapt("Gundzad", _p(key)) for key in ("vahlen", "aeloria", "motu", "khorash")}
    # Khorash, whose word it is, says it as it is; the others do not.
    assert forms["khorash"] == "Gundzad"
    assert forms["vahlen"] != forms["aeloria"] != forms["motu"]
    assert "z" not in forms["aeloria"].lower() and forms["motu"].endswith(("a", "e", "i", "o", "u"))
    # The same name always comes back the same: a reader can rely on it.
    assert adapt("Gundzad", _p("motu")) == forms["motu"]


def test_borrowed_forms_leave_out_the_own_tongue_and_any_that_say_it_as_it_is():
    rows = borrowed_forms("Loredolen", "aeloria", FAMILIES, ["vahlen", "aeloria", "motu", "khorash"],
                          {"motu": "Motu"})
    assert [row["tongue"] for row in rows] == ["motu"]
    assert rows[0]["label"] == "Motu" and rows[0]["name"].startswith("Ro")


def test_an_authored_inventory_is_respected():
    spec = {"sounds": {"consonants": ["t", "k", "n", "s", "l"], "vowels": ["a", "i", "u"]},
            "stems": [{"form": "tala"}, {"form": "kisu"}, {"form": "nalu"}], "fill_vowels": ("u",)}
    prof = profile(spec)
    said = adapt("Beorrik", prof).lower()
    assert set(said) <= {"t", "k", "n", "s", "l", "a", "i", "u"}, said


def test_the_gazetteer_lists_what_other_tongues_call_a_place(tmp_path):
    import json
    from world.gazetteer import _name_section, _World
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {
        "languages": {"C1": "khorash", "C2": "aeloria"},
        "realms": {"C1": "Gundzad"},
        "etymology": {"realms": {"C1": {
            "name": "Gundzad", "stem": "Gundzad", "lang": "khorash", "exonym": "Gundzad",
            "gloss": "throne of the underground",
            "roots": [{"form": "Gund", "meaning": "underground"}, {"form": "Zad", "meaning": "throne of"}]}},
            "cities": {"C2": {"name": "Loredolen", "stem": "Loredolen", "lang": "aeloria", "roots": []}}},
    }}))
    section, pronunciation = _name_section(_World(str(tmp_path)), "realms", "C1", "Gundzad")
    facts = {row["label"]: row["value"] for row in section["facts"]}
    assert facts["In other tongues"].startswith("Aeloria: ")
    # The same word is no "outsiders' name".
    assert "Outsiders call it" not in facts
    assert pronunciation["borrowed"][0]["tongue"] == "aeloria"


def test_khorash_reads_plain_t_from_its_own_phonology():
    # thrak is t + h in Khorash's roots; the loan profile must not report
    # that the tongue lacks plain t just because it never spells t alone.
    assert "t" in _p("khorash")["consonants"]
