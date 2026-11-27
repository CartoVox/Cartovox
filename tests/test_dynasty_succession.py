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
