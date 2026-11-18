"""The Checks report reads the prose itself: names as the world spells them,
and journey times against the map. Both stay quiet rather than guess."""

from __future__ import annotations

from test_gazetteer import build_world
from world.manuscript import create_book, create_chapter, update_manuscript
from world.manuscript.continuity_checks import WorldNames, edit_distance, nearest_titles
from world.manuscript.links import continuity_report


def _report(tmp_path, *chapters, scenes=None):
    world = str(build_world(tmp_path))
    create_book(world, "Book")
    for number, markdown in enumerate(chapters, start=1):
        create_chapter(world, "Book", f"Chapter {number}", markdown=markdown)
    for chapter, scene, details in scenes or ():
        update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": chapter,
                                  "scene": scene, "details": details})
    return continuity_report(world, "Book")


def _issues(report, kind):
    return [issue for chapter in report["chapters"] for issue in chapter["scene_issues"]
            if issue["kind"] == kind]


def test_edit_distance_counts_a_swapped_pair_as_one_slip():
    assert edit_distance("eastwatch", "eastwacth", 2) == 1
    assert edit_distance("highport", "highpory", 2) == 1
    assert edit_distance("highport", "lowland", 2) == 3  # past the limit


def test_a_name_one_slip_from_the_worlds_spelling_is_reported(tmp_path):
    report = _report(tmp_path, "They reached Eastwacth by nightfall. Highport was far behind.\n")
    spelling = _issues(report, "spelling")
    assert len(spelling) == 1, spelling
    assert "“Eastwacth”" in spelling[0]["message"] and "Eastwatch" in spelling[0]["message"]
    assert spelling[0]["scene_index"] == 0


def test_a_name_the_author_writes_often_is_meant_not_a_slip(tmp_path):
    prose = "Eastwick waited. Hours later Eastwick spoke.\n"
    assert _issues(_report(tmp_path, prose), "spelling") == []


def test_ordinary_words_and_geography_terms_are_never_names(tmp_path):
    # "Hollow" is a world name, but the book also writes "hollow" in lower
    # case; "Rivers" is one letter from no name and a geography term besides.
    prose = ("The hollow log was dry. Hallow ground, the priest said.\n\n"
             "Rivers ran high that spring.\n")
    assert _issues(_report(tmp_path, prose), "spelling") == []


def test_names_known_to_the_world_or_its_characters_pass():
    names = WorldNames(["Highport", "Eastwatch"], vocabulary=set(), also_known=["Highpart"])
    assert names.nearest("Highport") is None
    assert names.nearest("Highpart") is None  # a name the world once had
    assert names.nearest("Eastwach") == "Eastwatch"


def test_a_broken_link_names_the_page_it_was_probably_meant_for(tmp_path):
    report = _report(tmp_path, "See [[Highprot]] and [[Nowhere At All]].\n")
    links = {row["target"]: row for row in report["chapters"][0]["unresolved_links"]}
    assert links["Highprot"]["suggestions"] == ["Highport"]
    assert links["Nowhere At All"]["suggestions"] == []
    assert nearest_titles("x", ["X-ray"]) == []


def test_world_dossier_links_resolve_without_pages_but_bad_paths_still_fail(tmp_path, monkeypatch):
    from world import gazetteer
    original = gazetteer.build_gazetteer_index

    def with_fjord(world, *, write_cache):
        assert write_cache is False
        index = original(world, write_cache=write_cache)
        return {**index, 'entries': [*index['entries'], {
            'id': 'coasts:F1', 'kind': 'coasts', 'name': 'Aghlun Fjords',
            'lat': 40, 'lon': 10, 'page': None}]}

    monkeypatch.setattr(gazetteer, 'build_gazetteer_index', with_fjord)
    report = _report(tmp_path, 'See [[Aghlun Fjords]] and [[Aghlun Fjords#The coast]] '
                     'but [[wrong/Aghlun Fjords.md]] and [[Unknown Fjords]].')
    assert {row['target'] for row in report['chapters'][0]['unresolved_links']} == {
        'wrong/Aghlun Fjords.md', 'Unknown Fjords'}


def test_a_journey_far_too_short_for_the_distance_is_reported(tmp_path):
    report = _report(tmp_path, "Highport lay a week's ride from Eastwatch, or so the trader swore.\n")
    distance = _issues(report, "distance")
    assert len(distance) == 1, distance
    message = distance[0]["message"]
    assert "a week's ride" in message and "Highport to Eastwatch" in message
    assert "horseback" in message


def test_a_journey_inside_what_the_map_allows_is_not_reported(tmp_path):
    report = _report(tmp_path, "From Highport to Eastwatch is nine months' ride, if the roads hold.\n")
    assert _issues(report, "distance") == []


def test_an_unnamed_journey_reads_the_scene_cards_places(tmp_path):
    markdown = ("Highport at dawn.\n\n<!-- atlas:scene id=s1 -->\n\n"
                "After three days' ride they came to the gates.\n")
    report = _report(tmp_path, markdown, scenes=[
        ("Chapter 1", "open", {"location_id": "cities:C1", "pov": "Mara"}),
        ("Chapter 1", "s1", {"location_id": "cities:s1", "pov": "Mara"}),
    ])
    distance = _issues(report, "distance")
    assert len(distance) == 1 and distance[0]["scene"] == "s1", distance
    assert distance[0]["scene_index"] == 1


def test_a_claim_about_another_journey_far_into_a_scene_is_left_alone(tmp_path):
    markdown = ("Highport at dawn.\n\n<!-- atlas:scene id=s1 -->\n\n"
                + "They talked of nothing much. " * 40
                + "Her brother had once done it in three days' ride, he said.\n")
    report = _report(tmp_path, markdown, scenes=[
        ("Chapter 1", "open", {"location_id": "cities:C1"}),
        ("Chapter 1", "s1", {"location_id": "cities:s1"}),
    ])
    assert _issues(report, "distance") == []
