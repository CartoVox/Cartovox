"""Candidate cards: lit relief pictures, names in the brief's style, and
search-depth times worked out on this machine (1.0 polish, Create)."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world import preview
from world.config import PlanetConfig
from world.presets import get_preset_config
from world.preview import (candidate_name, render_lit_relief, search_pace,
                           structure_for_config)


@pytest.fixture(scope="module")
def small_world():
    cfg = dataclasses.replace(get_preset_config("balanced"), seed=60613, width=120, height=60)
    grid, _tec, elev, land = structure_for_config(cfg, 60613)
    return grid, elev, land


def test_the_card_is_drawn_at_twice_the_grid_with_land_and_sea_where_the_mask_says(small_world):
    grid, elev, land = small_world
    image = np.asarray(render_lit_relief(grid, elev, land), dtype=float)
    assert image.shape == (land.shape[0] * 2, land.shape[1] * 2, 3)
    # Away from the coast, sea is drawn bluer than it is red and land is
    # not: the coast moves at most half a cell from the simulation's own.
    inland = land & np.all(grid.neighbors8(land), axis=0)
    offshore = ~land & ~np.any(grid.neighbors8(land), axis=0)
    centres = image[1::2, 1::2]
    sea_blue = centres[offshore][:, 2] - centres[offshore][:, 0]
    land_blue = centres[inland][:, 2] - centres[inland][:, 0]
    assert sea_blue.min() > 0
    assert np.median(land_blue) < 0


def test_a_card_name_follows_the_briefs_naming_rules():
    cfg = PlanetConfig()
    assert candidate_name(cfg, 41) == candidate_name(cfg, 41)
    names = {candidate_name(cfg, seed) for seed in range(1, 25)}
    assert len(names) > 18 and all(names)
    plain = dataclasses.replace(cfg, name_apostrophe_policy="forbid")
    assert not any("'" in candidate_name(plain, seed) for seed in range(1, 60))
    # A forbidden family is never drawn: forbidding all but one leaves
    # that one's names, the same as allowing it alone.
    from world.names import family_order
    only = dataclasses.replace(cfg, name_allowed_families=("shen",))
    rest = dataclasses.replace(cfg, name_forbidden_families=tuple(
        family for family in family_order() if family != "shen"))
    assert [candidate_name(only, seed) for seed in range(1, 6)] == \
        [candidate_name(rest, seed) for seed in range(1, 6)]


def test_every_card_carries_its_name():
    card = preview.generate_preview(7, preset="balanced", width=60, height=30)
    assert isinstance(card.get("name"), str) and card["name"]


def test_search_pace_times_one_card_and_names_the_workers(monkeypatch):
    monkeypatch.setattr(preview, "_PACE", {})
    calls = []
    monkeypatch.setattr(preview, "generate_preview",
                        lambda seed, **kwargs: calls.append(seed) or {})
    pace = search_pace()
    assert calls == [60613, 60614]
    assert pace["per_card_seconds"] >= 0
    assert set(pace["workers"]) == {str(depth) for depth in preview.SEARCH_DEPTHS}
    assert all(workers >= 1 for workers in pace["workers"].values())
    # Timed once per process.
    search_pace()
    assert calls == [60613, 60614]


def test_build_choices_carry_the_reference_time_before_one_is_timed_here():
    from world.generation_preflight import make_choices
    rows = make_choices(cfg=PlanetConfig(), history=[])
    for row in rows.values():
        assert row["time_known"] is False
        assert row["reference_time"]
