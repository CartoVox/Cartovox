"""Unit tests for B10 Dynasty & succession studio, continuity checks, and poster exports."""

from __future__ import annotations

import json
from pathlib import Path

from world import dynasty, manifest as world_manifest, precommit_hold, storage as world_storage
from world.manuscript import books, characters, check_report
from studio_routes.society import get_dynasty


def _make_world(tmp_path: Path) -> str:
    wdir = tmp_path / "world"
    wdir.mkdir()
    (wdir / "world.json").write_text(json.dumps({"id": "w1", "name": "Valoria"}), encoding="utf-8")
    (wdir / "world_summary.json").write_text(json.dumps({
        "planet": {"seed": 7, "radius_km": 6371.0},
        "names": {"realms": {"C1": "Valoria"}},
    }), encoding="utf-8")
    (wdir / "world_lore.json").write_text(json.dumps({
        "world_name": "Valoria",
        "realms": [{"id": "C1", "name": "Valoria", "capital": "Sunhaven"}],
    }), encoding="utf-8")
    # Seed characters via codex/characters/*.md (the GEDCOM/family store).
    characters.create_character(str(wdir), "Aldric", {
        "house": "Vane", "born": "400", "pronouns": "he/him", "spouses": "Seraphina",
    })
    characters.create_character(str(wdir), "Seraphina", {
        "house": "Maren", "born": "402", "pronouns": "she/her", "spouses": "Aldric",
    })
    characters.create_character(str(wdir), "Elara", {
        "house": "Vane", "born": "422", "pronouns": "she/her", "parents": "Aldric, Seraphina",
    })
    characters.create_character(str(wdir), "Corvin", {
        "house": "Vane", "born": "425", "pronouns": "he/him", "parents": "Aldric, Seraphina",
    })
    characters.create_character(str(wdir), "Bram", {
        "house": "Vane", "born": "420", "pronouns": "he/him", "parents": "Aldric",
    })
    characters.create_character(str(wdir), "Rowan", {
        "house": "Vane", "born": "405", "pronouns": "he/him",
    })
    return str(wdir)


def test_dynasty_branches_reigns_and_all_five_succession_laws(tmp_path):
    wdir = _make_world(tmp_path)
    state = dynasty.read(wdir)
    assert len(state["members"]) == 6
    assert dynasty.FILE in world_manifest.AUTHORITATIVE_FILES
    assert dynasty.FILE in world_storage.AUTHORED_FILES
    assert dynasty.FILE in precommit_hold.NOT_RESTORED

    # Mark Bram illegitimate, Corvin cadet, Aldric III with reign dates.
    base_members = {
        "Aldric": {"name": "Aldric", "house": "Vane", "branch": "main", "sex": "M", "born": "400",
                   "regnal_number": "III", "reign_start": "420", "reign_end": "", "spouses": ["Seraphina"]},
        "Elara": {"name": "Elara", "house": "Vane", "branch": "main", "sex": "F", "born": "422",
                  "parents": ["Aldric", "Seraphina"]},
        "Corvin": {"name": "Corvin", "house": "Vane", "cadet_house": "Vane-West", "branch": "cadet", "sex": "M",
                   "born": "425", "parents": ["Aldric", "Seraphina"]},
        "Bram": {"name": "Bram", "house": "Vane", "branch": "illegitimate", "sex": "M", "born": "420",
                 "parents": ["Aldric"]},
        "Rowan": {"name": "Rowan", "house": "Vane", "branch": "main", "sex": "M", "born": "405"},
    }

    # 1. Male-preference primogeniture: Corvin (legitimate son, 425) ahead of Elara (elder daughter, 422); Bram excluded.
    updated = dynasty.update(wdir, {
        "revision": state["revision"],
        "members": base_members,
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "primogeniture", "ruler_id": "Aldric"}],
    })
    assert updated["thrones"][0]["current_heir"]["id"] == "Corvin"
    assert all(r["id"] != "Bram" for r in updated["thrones"][0]["line_of_succession"])
    # The heir's reason reaches the Dynasty studio as a message it can say
    # in the reader's language, not English alone.
    answer = get_dynasty("w1", wdir, {}, {}).body
    heir = answer["thrones"][0]["current_heir"]
    assert heir["reason"] == "eldest eligible child"
    assert heir["i18n"]["reason"]["key"] == "eldest eligible child"

    # 2. Absolute cognatic: Elara (born 422) ahead of Corvin (born 425).
    updated = dynasty.update(wdir, {
        "revision": updated["revision"],
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "absolute", "ruler_id": "Aldric"}],
    })
    assert updated["thrones"][0]["current_heir"]["id"] == "Elara"

    # 3. Agnatic (Salic): Elara excluded completely; Corvin inherits.
    updated = dynasty.update(wdir, {
        "revision": updated["revision"],
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "agnatic", "ruler_id": "Aldric"}],
    })
    assert updated["thrones"][0]["current_heir"]["id"] == "Corvin"
    assert all(r["id"] != "Elara" for r in updated["thrones"][0]["line_of_succession"])

    # 4. Tanistry: senior adult house kin Rowan (born 405, non-child) ahead of children when no tanist designated.
    updated = dynasty.update(wdir, {
        "revision": updated["revision"],
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "tanistry", "ruler_id": "Aldric"}],
    })
    assert updated["thrones"][0]["current_heir"]["id"] == "Rowan"

    # 5. Elective: explicitly elected heir Elara wins.
    updated = dynasty.update(wdir, {
        "revision": updated["revision"],
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "elective",
                     "ruler_id": "Aldric", "elective_heir_id": "Elara"}],
    })
    assert updated["thrones"][0]["current_heir"]["id"] == "Elara"

    # Poster exports (SVG & PDF) contain regnal number, reign dates, branches, and current heir.
    svg = dynasty.poster_svg(wdir)
    assert "<svg" in svg
    assert "Aldric III" in svg
    assert "r. 420–present" in svg
    assert "Vane-West (cadet)" in svg
    assert "CURRENT HEIR" in svg

    pdf_bytes = dynasty.poster_pdf(wdir)
    assert pdf_bytes.startswith(b"%PDF-") and len(pdf_bytes) > 800


def test_manuscript_continuity_flags_prose_naming_wrong_heir(tmp_path):
    wdir = _make_world(tmp_path)
    state = dynasty.read(wdir)
    dynasty.update(wdir, {
        "revision": state["revision"],
        "members": {
            "Aldric": {"name": "Aldric", "house": "Vane", "branch": "main", "sex": "M", "born": "400", "regnal_number": "III"},
            "Elara": {"name": "Elara", "house": "Vane", "branch": "main", "sex": "F", "born": "422", "parents": ["Aldric"]},
            "Corvin": {"name": "Corvin", "house": "Vane", "branch": "main", "sex": "M", "born": "425", "parents": ["Aldric"]},
            "Bram": {"name": "Bram", "house": "Vane", "branch": "illegitimate", "sex": "M", "born": "420", "parents": ["Aldric"]},
        },
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "absolute", "ruler_id": "Aldric"}],
    })
    # Under absolute primogeniture, Elara is the heir — naming Corvin as heir must be flagged.
    book = books.create_book(wdir, "The Succession Chronicle")
    ch = books.create_chapter(
        wdir, book["id"], "Chapter One",
        markdown="The heralds proclaimed Corvin as heir to the Crown of Valoria before the court.\n",
    )
    ch_file = ch["chapters"][-1]["file"]
    report = check_report.continuity_report(wdir, book["id"])
    succ_issues = [item for ch_row in report["chapters"] for item in ch_row["scene_issues"]
                   if item["kind"] == "succession"]
    assert len(succ_issues) == 1
    assert "Corvin" in succ_issues[0]["message"]
    assert "Elara" in succ_issues[0]["message"]

    # Fixing the prose to name Elara clears the finding.
    books.save_chapter(wdir, book["id"], ch_file,
                       "The heralds proclaimed Elara as heir to the Crown of Valoria before the court.\n")
    clean_report = check_report.continuity_report(wdir, book["id"])
    clean_issues = [item for ch_row in clean_report["chapters"] for item in ch_row["scene_issues"]
                    if item["kind"] == "succession"]
    assert clean_issues == []


def _person(mid, name, sex, born, parents=(), died="", branch="main"):
    return {
        "id": mid, "name": name, "sex": sex, "born": str(born), "died": died,
        "parents": list(parents), "branch": branch, "house": "Vane",
    }


def _line(members, throne):
    result = dynasty.calculate_succession(members, throne)
    return result, [row["id"] for row in result["line_of_succession"]]


def _vane_house():
    return [
        _person("Aldric", "Aldric", "M", 400),
        _person("Elara", "Elara", "F", 422, ["Aldric"]),
        _person("Corvin", "Corvin", "M", 425, ["Aldric"]),
        _person("Mira", "Mira", "F", 428, ["Aldric"]),
        _person("Nia", "Nia", "F", 450, ["Corvin"]),
        _person("Bram", "Bram", "M", 420, ["Aldric"], branch="illegitimate"),
        _person("Quinn", "Quinn", "U", 421, ["Aldric"]),
    ]


def test_female_preference_and_female_only_follow_the_male_laws(tmp_path):
    """Female-preference mirrors male-preference; female-only mirrors Salic."""
    house = _vane_house()
    throne = {"law": "primogeniture", "ruler_id": "Aldric"}
    # Unknown sex stays with the sons, and a son's daughter follows him.
    _, male = _line(house, throne)
    assert male[0] == "Quinn"
    assert male.index("Corvin") < male.index("Elara")
    assert "Nia" in male and "Bram" not in male

    _, female_pref = _line(house, {"law": "female_preference", "ruler_id": "Aldric"})
    assert female_pref[0] == "Quinn"
    assert female_pref.index("Elara") < female_pref.index("Mira") < female_pref.index("Corvin")
    assert "Bram" not in female_pref

    # Female-only is the female line: a son is out, and so is his daughter.
    # Unknown sex stays eligible, as it does under agnatic.
    _, female_only = _line(house, {"law": "female_only", "ruler_id": "Aldric"})
    assert female_only == ["Quinn", "Elara", "Mira"]

    without_quinn = [m for m in house if m["id"] != "Quinn"]
    _, daughters_first = _line(without_quinn, {"law": "female_preference", "ruler_id": "Aldric"})
    assert daughters_first[:4] == ["Elara", "Mira", "Corvin", "Nia"]
    _, women_only = _line(without_quinn, {"law": "female_only", "ruler_id": "Aldric"})
    assert women_only == ["Elara", "Mira"]

    # The same house, saved, keeps the new law id and does not grow a custom block.
    wdir = _make_world(tmp_path)
    state = dynasty.read(wdir)
    updated = dynasty.update(wdir, {
        "revision": state["revision"],
        "thrones": [{"id": "t1", "name": "Crown of Valoria", "house": "Vane",
                     "law": "female_only", "ruler_id": "Aldric"}],
    })
    assert updated["thrones"][0]["current_heir"]["id"] == "Elara"
    assert all(row["id"] != "Corvin" for row in updated["thrones"][0]["line_of_succession"])
    saved = json.loads((Path(wdir) / dynasty.FILE).read_text(encoding="utf-8"))
    assert saved["thrones"][0]["law"] == "female_only"
    assert "custom" not in saved["thrones"][0]
    listed = [row["id"] for row in updated["laws"]]
    assert listed == list(dynasty.SUCCESSION_LAWS)


def test_author_written_succession_law_uses_its_parameters():
    house = [m for m in _vane_house() if m["id"] != "Quinn"]
    # Youngest woman, and a granddaughter through a son still stands in his place.
    youngest, line = _line(house, {
        "law": "custom", "ruler_id": "Aldric",
        "custom": {"name": "Youngest daughter", "sex": "female", "order": "youngest", "kin": "children"},
    })
    assert youngest["law_label"] == "Youngest daughter"
    assert line == ["Mira", "Nia", "Elara"]
    assert youngest["current_heir"]["reason"] == "youngest eligible child"

    # Eldest woman: the son's daughter follows his place, ahead of the younger daughter.
    # Female-only (the built-in) would have dropped Nia; a written sex rule does not.
    _, eldest = _line(house, {
        "law": "custom", "ruler_id": "Aldric",
        "custom": {"name": "", "sex": "female", "order": "eldest", "kin": "children"},
    })
    assert eldest == ["Elara", "Nia", "Mira"]

    # An elected man cannot take a women-only law; the eldest woman does.
    blocked, blocked_line = _line(house, {
        "law": "custom", "ruler_id": "Aldric", "elective_heir_id": "Corvin",
        "custom": {"sex": "female", "order": "elective", "kin": "children"},
    })
    assert blocked_line[0] == "Elara"
    assert blocked["law_label"] == "Your own law"

    elected, elected_line = _line(house, {
        "law": "custom", "ruler_id": "Aldric", "elective_heir_id": "Mira",
        "custom": {"name": "Chosen daughter", "sex": "female", "order": "elective", "kin": "children"},
    })
    assert elected["law_label"] == "Chosen daughter"
    assert elected_line[0] == "Mira"
    assert elected["current_heir"]["reason"] == "elected heir"

    kin = [
        _person("Mara", "Mara", "F", 340, died="360"),
        _person("Edmund", "Edmund", "M", 370, ["Mara"], died="395"),
        _person("Ulric", "Ulric", "M", 375, ["Mara"], died="396"),
        _person("Aldric", "Aldric", "M", 400, ["Edmund"]),
        _person("Torin", "Torin", "M", 398, ["Edmund"]),
        _person("Sibley", "Sibley", "F", 399, ["Edmund"], died="420"),
        _person("Pella", "Pella", "F", 420, ["Sibley"]),
        _person("Cress", "Cress", "F", 397, ["Ulric"]),
    ]
    base = {"law": "custom", "ruler_id": "Aldric", "custom": {"sex": "female", "order": "eldest"}}

    _, children_only = _line(kin, {**base, "custom": {**base["custom"], "kin": "children"}})
    assert children_only == []

    _, siblings = _line(kin, {**base, "custom": {**base["custom"], "kin": "siblings"}})
    assert siblings == ["Pella"]

    _, cousins = _line(kin, {**base, "custom": {**base["custom"], "kin": "cousins"}})
    assert cousins[0] == "Pella" and "Cress" in cousins and "Torin" not in cousins

    no_niece = [m for m in kin if m["id"] not in ("Sibley", "Pella")]
    _, siblings_without_niece = _line(no_niece, {**base, "custom": {**base["custom"], "kin": "siblings"}})
    assert siblings_without_niece == []
    _, cousin_heir = _line(no_niece, {**base, "custom": {**base["custom"], "kin": "cousins"}})
    assert cousin_heir == ["Cress"]


def test_saved_throne_keeps_its_law_until_the_author_changes_it(tmp_path):
    wdir = _make_world(tmp_path)
    path = Path(wdir) / dynasty.FILE
    original = {
        "version": 1,
        "members": {
            "Bram": {"name": "Bram", "branch": "illegitimate", "sex": "M", "born": "420", "parents": ["Aldric"]},
        },
        "thrones": [
            {"id": "t1", "name": "Crown of Valoria", "house": "Vane",
             "law": "primogeniture", "ruler_id": "Aldric", "elective_heir_id": ""},
            {"id": "t2", "name": "Crown of the March", "house": "Vane",
             "law": "agnatic", "ruler_id": "Aldric", "elective_heir_id": ""},
        ],
    }
    path.write_text(json.dumps(original, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    before = path.read_bytes()
    state = dynasty.read(wdir)
    assert path.read_bytes() == before
    assert [throne["law"] for throne in state["thrones"]] == ["primogeniture", "agnatic"]
    assert all("custom" not in throne for throne in state["thrones"])
    assert state["thrones"][0]["current_heir"]["id"] == "Corvin"

    # A custom block sent beside an existing law is dropped, and the other throne stays.
    updated = dynasty.update(wdir, {
        "revision": state["revision"],
        "thrones": [
            {"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "primogeniture",
             "ruler_id": "Aldric", "elective_heir_id": "",
             "custom": {"name": "Should not stick", "sex": "female", "order": "youngest", "kin": "cousins"}},
            {"id": "t2", "name": "Crown of the March", "house": "Vane", "law": "agnatic",
             "ruler_id": "Aldric", "elective_heir_id": ""},
        ],
    })
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["thrones"][0]["law"] == "primogeniture"
    assert saved["thrones"][1]["law"] == "agnatic"
    assert all("custom" not in throne for throne in saved["thrones"])
    assert set(saved["thrones"][0]) == {"id", "name", "house", "law", "ruler_id", "elective_heir_id"}
    assert updated["thrones"][0]["current_heir"]["id"] == "Corvin"

    written = dynasty.update(wdir, {
        "revision": updated["revision"],
        "thrones": [
            {"id": "t1", "name": "Crown of Valoria", "house": "Vane", "law": "custom",
             "ruler_id": "Aldric", "elective_heir_id": "",
             "custom": {"name": "  Youngest daughter  ", "sex": "nope", "order": "sideways", "kin": "empire"}},
            {"id": "t2", "name": "Crown of the March", "house": "Vane", "law": "agnatic",
             "ruler_id": "Aldric", "elective_heir_id": ""},
        ],
    })
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["thrones"][1]["law"] == "agnatic"
    assert "custom" not in saved["thrones"][1]
    assert saved["thrones"][0]["custom"] == {
        "name": "Youngest daughter", "sex": "any", "order": "eldest", "kin": "children",
    }
    # Unknown parameters fall back to any sex, eldest, children: Elara, the elder daughter.
    assert written["thrones"][0]["law_label"] == "Youngest daughter"
    assert written["thrones"][0]["current_heir"]["id"] == "Elara"
    assert written["thrones"][1]["current_heir"]["id"] == "Corvin"
    poster = dynasty.poster_svg(wdir, throne_id="t1")
    assert "Youngest daughter" in poster


def test_a_poster_grows_with_the_family_and_cuts_no_name(tmp_path, monkeypatch):
    import re
    long = "Archduchess Maximiliana Theodora of the Northern Isles"
    members = [{"id": f"m{index}", "name": f"{long} {index}", "regnal_number": "III", "branch": "main",
                "house": "The Most Ancient House of Vane-Tempest", "born": "1180", "died": "1250",
                "reign_start": "1200", "reign_end": "1249", "spouses": [],
                "parents": [f"m{(index - 1) // 3}"] if index else []} for index in range(40)]
    monkeypatch.setattr(dynasty, "read", lambda _dir: {"members": members, "thrones": []})
    svg = dynasty.poster_svg(str(tmp_path))
    assert all(f"{long} {index} III<" in svg for index in range(40)) and "r. 1200–1249 · 1180 – 1250<" in svg
    pdf = dynasty.poster_pdf(str(tmp_path))
    width, height = map(float, re.search(rb"/MediaBox \[ 0 0 ([\d.]+) ([\d.]+)", pdf).groups())
    # Twenty-seven cards stand side by side in the widest row, each over two inches wide.
    assert width / 72 > 27 * 2 and height / 72 >= 8.27
    assert dynasty._fitted("Ann", 14, 186) == 14 and dynasty._fitted(long, 14, 186, bold=True) < 8


def test_a_saved_tree_still_follows_the_characters_own_pages(tmp_path):
    """The studio sends every member on every save. A save that changed only a
    regnal number used to freeze each name, year and parent it repeated: a
    character renamed later kept the old name in the tree, for good."""
    wdir = _make_world(tmp_path)
    state = dynasty.read(wdir)
    sent = {row["id"]: {key: row[key] for key in (
        "name", "house", "cadet_house", "branch", "parents", "spouses", "sex", "born", "died",
        "regnal_number", "reign_start", "reign_end")} for row in state["members"]}
    sent["Aldric"].update({"regnal_number": "III", "reign_start": "420"})
    sent["dyn-1"] = {"name": "Oswin", "parents": ["Aldric"], "born": "430"}
    dynasty.update(wdir, {"revision": state["revision"], "members": sent})
    page = Path(wdir) / "codex" / "characters" / "Corvin.md"
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace("name: Corvin", "name: Corvinus", 1).replace("425", "427", 1), encoding="utf-8")
    after = {row["id"]: row for row in dynasty.read(wdir)["members"]}
    assert after["Corvin"]["name"] == "Corvinus" and after["Corvin"]["born"] == "427"
    assert set(after["Corvin"]["parents"]) == {"Aldric", "Seraphina"}
    assert after["Aldric"]["regnal_number"] == "III" and after["dyn-1"]["parents"] == ["Aldric"]
    # A deleted page takes its person off the tree.
    page.unlink()
    assert "Corvin" not in {row["id"] for row in dynasty.read(wdir)["members"]}
    # A sketched member the author removes is gone too.
    dynasty.update(wdir, {"members": {"dyn-1": None}})
    assert "dyn-1" not in {row["id"] for row in dynasty.read(wdir)["members"]}


def test_a_dead_ruler_does_not_reign_to_the_present():
    assert dynasty._reign({"reign_start": "420", "died": "451"}) == "r. 420–451"
    assert dynasty._reign({"reign_start": "420"}) == "r. 420–present"
    assert dynasty._reign({"died": "451"}) == ""
