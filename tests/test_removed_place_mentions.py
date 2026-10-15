"""Only saved rebuild release evidence supports removed-place prose advisories."""
import hashlib
import json

import pytest

from test_gazetteer import build_world
from world import name_continuity as nc
from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.canon import accept_finding, restore_finding
from world.manuscript.check_coverage import input_fingerprint
from world.manuscript.links import continuity_report
from world.manuscript.removed_places import released_places, removed_place_issues


def _release(name="Lostford", bucket="cities", ident="t9", **extra):
    return {"name": name, "bucket": bucket, "feature_id": ident, "released_by": "rebuild", **extra}


def _issues(text, releases=None, live=(), people=(), scenes=None):
    return removed_place_issues([{"id": "open", "text": text}],
        scenes or [{"id": "open"}], {"open": "Scene 1"}, releases or [_release()], live, people)


def _saved(tmp_path, text="They reached Lostford by nightfall."):
    root = build_world(tmp_path)
    create_book(str(root), "Book")
    create_chapter(str(root), "Book", "Arrival", markdown=text)
    nc.write_released(str(root), {"released_names": [_release()], "released_entries": []}, {})
    return root


def _findings(report, key="scene_issues"):
    return [row for chapter in report["chapters"] for row in chapter[key] if row["kind"] == "removed-place"]


def test_exact_plain_prose_has_quote_scene_and_recorded_identity():
    issue, = _issues("At dusk they reached Lostford. Lostford slept.")
    assert issue["quote"] == "Lostford"
    assert issue["excerpt"] == "At dusk they reached Lostford."
    assert issue["scene"] == "open"
    assert issue["kind_label"] == "Removed place"
    assert issue["released_places"] == [_release()]
    assert "not a claim" in issue["world"]
    assert _issues("Lostfordian stories.") == []
    assert _issues("They arrived at Elsewhere.") == []


def test_a_leading_article_matches_in_either_case_and_the_name_exactly():
    varn = [_release("The Varn", "rivers", "R1")]
    assert _issues("They forded the Varn at dawn.", varn)[0]["quote"] == "the Varn"
    assert _issues("The Varn ran high.", varn)[0]["quote"] == "The Varn"
    assert _issues("They forded the varn.", varn) == [] and _issues("Thevarn.", varn) == []
    assert _issues("Lostford, then lostford.")[0]["excerpt"] == "Lostford, then lostford."
    assert _issues("A rose by the lostford.") == []


def test_a_thousand_released_names_are_found_in_one_pass_over_a_chapter():
    import time
    releases = [_release(f"Place{index:04d}", ident=f"t{index}") for index in range(1000)]
    text = ("The road wound through quiet hills and over old bridges. " * 500) + "They reached Place0999."
    started = time.perf_counter()
    issue, = _issues(text, releases)
    assert issue["quote"] == "Place0999" and time.perf_counter() - started < .2


@pytest.mark.parametrize("text", ["They remembered Lostford.", "The ruins of Lostford stood.",
    "Lostford had once been their home.", "Years ago Lostford stood here.",
    "Lostford no longer stood.", "Former Lostford was a memory.",
    "<!-- Lostford -->", "[[Lostford]]", "[Lostford](notes.md)",
    "`Lostford`", "```text\nLostford\n```", "~~~\nLostford\n~~~"])
def test_explicit_history_and_nonprose_are_left_alone(text):
    assert _issues(text) == []


def test_current_character_and_dated_context_collisions_are_left_alone():
    assert _issues("Lostford spoke.", live=["lostford"]) == []
    assert _issues("Lostford spoke.", people=["lostford"]) == []
    assert _issues("Lostford spoke.", scenes=[{"id": "open", "pov": "Lostford"}]) == []
    assert _issues("Lostford stood.", scenes=[{"id": "open", "year": 20}]) == []
    # History in one sentence does not hide a later unqualified mention.
    assert len(_issues("Lostford was a ruin. They travelled to Lostford.")) == 1


def test_only_supported_recorded_releases_are_candidates(tmp_path):
    path = tmp_path / nc.RELEASED_FILE
    assert released_places(str(tmp_path)) == []
    path.write_text(json.dumps({"version": 1, "released_names": [
        _release(), _release(), _release("Ash", "cultures"),
        _release("Invented", released_by="author"), _release("River")], "released_entries": [_release(ident="t10")]}))
    assert released_places(str(tmp_path)) == [_release(), _release(ident="t10")]
    assert len(_issues("Lostford stood.", released_places(str(tmp_path)))) == 1


@pytest.mark.parametrize("value", [[1], {"version": True}, {"version": 2}, {"version": 1, "released_entries": [1]},
                                   {"version": 1, "released_names": {}},
                                   {"version": 1, "released_names": [_release(ident="")]}])
def test_damaged_or_unknown_review_is_unavailable_not_zero(tmp_path, value):
    root = _saved(tmp_path)
    (root / nc.RELEASED_FILE).write_text(json.dumps(value))
    report = continuity_report(str(root), "Book")
    row = next(item for item in report["coverage"]["checks"] if item["id"] == "removed_places")
    assert row["status"] == "unavailable"
    assert not report["coverage"]["complete"]
    assert _findings(report) == []


def test_real_rebuild_release_writer_and_report_preserve_every_saved_byte(tmp_path):
    root = _saved(tmp_path)
    # Actual identity carry path, not a guessed old gazetteer diff: the authored
    # settlement note is released when its old t9 identity has no pairing.
    (root / "lore_overrides.json").write_text(json.dumps({"settlements": {"t9": {"history": "Founded by travellers"}}}))
    before = {"names": {"cities": {"t9": "Lostford"}}, "sites": {"cities": {"t9": [0, 0]}}}
    released = nc.carry_author_data(str(root), {"cities": {}}, before)
    nc.write_released(str(root), released, {"cities": {"C1": "Highport"}})
    def hashes():
        return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in root.rglob("*") if path.is_file()}
    # Warm read caches before proving the check itself writes nothing.
    continuity_report(str(root), "Book")
    saved = hashes()
    report = continuity_report(str(root), "Book")
    issue, = _findings(report)
    assert issue["released_places"][0]["feature_id"] == "t9"
    assert issue["actions"] == [{"kind": "jump"}, {"kind": "accept"}]
    assert hashes() == saved


def test_accept_restore_and_canon_remain_advisory(tmp_path):
    root = _saved(tmp_path)
    issue, = _findings(continuity_report(str(root), "Book"))
    accept_finding(str(root), "Book", issue)
    report = continuity_report(str(root), "Book")
    assert not _findings(report)
    assert _findings(report, "accepted")[0]["id"] == issue["id"]
    restore_finding(str(root), "Book", issue["id"])
    (root / "codex" / "Continuity_Log.md").write_text("Lostford still stands in the book after the rebuild.\n")
    report = continuity_report(str(root), "Book")
    assert not _findings(report)
    assert _findings(report, "settled")[0]["settled"]["by"] == "log"


def test_release_freshness_and_legacy_missing_review(tmp_path):
    root = _saved(tmp_path)
    first = input_fingerprint(str(root), "Book")
    (root / nc.RELEASED_FILE).unlink()
    assert input_fingerprint(str(root), "Book") != first
    report = continuity_report(str(root), "Book")
    row = next(item for item in report["coverage"]["checks"] if item["id"] == "removed_places")
    assert row["status"] == "not_applicable"
    assert not _findings(report)


def test_live_registry_name_or_dated_scene_does_not_mean_removed(tmp_path):
    root = _saved(tmp_path, "They returned to Highport and Lostford.")
    nc.write_released(str(root), {"previous": nc.read_released(str(root)), "released_names": [_release("Highport")], "released_entries": []}, {})
    assert [issue["quote"] for issue in _findings(continuity_report(str(root), "Book"))] == ["Lostford"]
    update_manuscript(str(root), {"action": "set_scene", "book": "Book", "chapter": "Arrival", "scene": "open", "details": {"year": 20}})
    assert _findings(continuity_report(str(root), "Book")) == []


def test_book_viewpoint_character_and_unreadable_vault_are_not_place_evidence(tmp_path, monkeypatch):
    root = _saved(tmp_path)
    create_chapter(str(root), "Book", "Elsewhere", markdown="A quiet morning.")
    update_manuscript(str(root), {"action": "set_scene", "book": "Book", "chapter": "Elsewhere",
                                  "scene": "open", "details": {"pov": "Lostford"}})
    assert _findings(continuity_report(str(root), "Book")) == []
    from world.manuscript.characters import create_character
    create_character(str(root), "Mara")
    from world.manuscript import check_report
    original = check_report._read_text
    def unreadable(path):
        if str(path).endswith("Mara.md"):
            raise PermissionError("Unreadable character/vault evidence")
        return original(path)
    monkeypatch.setattr(check_report, "_read_text", unreadable)
    report = continuity_report(str(root), "Book")
    coverage = next(row for row in report["coverage"]["checks"] if row["id"] == "removed_places")
    assert coverage["status"] == "unavailable"
    assert not _findings(report)


@pytest.mark.parametrize("known,category", [("County of Crownhaven", "live"), ("Lord Crownhaven", "person")])
def test_retired_name_inside_longer_live_or_character_name_is_not_a_removed_mention(known, category):
    values = {"live": [known]} if category == "live" else {"people": [known]}
    releases = [_release("Crownhaven")]
    assert _issues(f"The {known} signs the treaty.", releases, **values) == []
    issue, = _issues(f"The {known} signs the treaty. They travelled to Crownhaven.", releases, **values)
    assert issue["excerpt"] == "They travelled to Crownhaven."
