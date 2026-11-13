"""Checks share their journeys: a dated journey reads its year's state and
ground once for the report, and a re-run keeps the routes it solved while
the world stays as it was. The findings are the same either way."""

from __future__ import annotations

import pytest

from test_continuity_golden import _golden_world
from world.manuscript import journeys
from world.manuscript.links import continuity_report
from world.travel import RoutingContext, solve_travel_route


def _without_time(report):
    return {key: value for key, value in report.items() if key != "checked_at"}


@pytest.fixture()
def world(tmp_path):
    journeys.ROUTES.clear()
    yield _golden_world(tmp_path)
    journeys.ROUTES.clear()


def test_dated_journeys_on_one_context_answer_as_each_alone(world):
    context = RoutingContext(world)
    for year in (400, 412):
        for start, end, mode in (("C1", "s1", "horse"), ("s1", "C1", "foot")):
            alone = solve_travel_route(world, start, end, mode=mode, season="midsummer",
                                       brief=True, year=year)
            for _ in range(2):
                shared = solve_travel_route(world, start, end, mode=mode, season="midsummer",
                                            brief=True, year=year, context=context)
                assert shared == alone
    # One state and one ground a year, however many journeys read them.
    assert sorted(key[1] for key in context.kept if key[0] == "state") == [400, 412]
    assert sum(key[0] == "ground" for key in context.kept) == 2


def test_a_year_turning_journey_on_one_context_answers_as_alone(world):
    turns = [(30.0, 413)]
    alone = solve_travel_route(world, "C1", "s1", mode="horse", season="midsummer",
                               brief=True, year=412, year_turns=turns)
    context = RoutingContext(world)
    shared = solve_travel_route(world, "C1", "s1", mode="horse", season="midsummer",
                                brief=True, year=412, year_turns=turns, context=context)
    assert shared == alone


def test_a_rerun_of_checks_solves_no_journey_again_and_reports_the_same(world, monkeypatch):
    first = continuity_report(world, "Book")
    solved = []
    original = journeys.solve_travel_route
    monkeypatch.setattr(journeys, "solve_travel_route",
                        lambda *args, **kw: solved.append(args) or original(*args, **kw))
    again = continuity_report(world, "Book")
    assert solved == []
    assert _without_time(again) == _without_time(first)
    # A changed world solves its journeys afresh.
    path = f"{world}/world_config.json"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\n")
    fresh = continuity_report(world, "Book")
    assert solved
    assert [chapter["scene_issues"] for chapter in fresh["chapters"]] == \
        [chapter["scene_issues"] for chapter in first["chapters"]]
