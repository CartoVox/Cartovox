"""Candidates for an imported or drawn map (world/import_candidates.py).

What the author supplied is the same on every card; what the seed raises
inside it is not. A map that fixes its own heights leaves nothing to choose
and says so. A chosen card's build keeps its promise, and a cancelled search
stops.
"""
from __future__ import annotations

import base64
import io
import json
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageDraw

from studio_routes.jobs import _terrain_upload
from world import import_candidates as ic

INPUTS = {"brief": None, "overrides": {}, "planet_profile": None, "tectonic_intent": None}


def _png(image) -> bytes:
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _url(data: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode()


def _mask() -> bytes:
    image = Image.new("L", (240, 120), 0)
    pen = ImageDraw.Draw(image)
    pen.ellipse((40, 25, 135, 90), fill=255)
    pen.ellipse((145, 40, 200, 80), fill=255)
    return _png(image)


def _plates() -> bytes:
    picture = np.full((120, 240, 3), (65, 125, 195), np.uint8)
    picture[:, :88] = (210, 140, 80)
    picture[:, 88:150] = (90, 180, 90)
    return _png(Image.fromarray(picture))


def _heights() -> bytes:
    _rows, columns = np.mgrid[:120, :240]
    buffer = io.BytesIO()
    np.save(buffer, (np.sin(columns / 15.0) * 800 + 900).astype(np.float32))
    return buffer.getvalue()


def _upload(*, plates=False, heights=False, drawn=False) -> dict:
    guides = {}
    if plates:
        guides["tectonic"] = {"name": "plates.png", "data_url": _url(_plates()),
                              "format": "plate-colors"}
    if heights:
        guides["height"] = {"name": "height.npy",
                            "data_url": _url(_heights(), "application/octet-stream")}
    body = {"name": "mask.png", "data_url": _url(_mask()),
            "interpretation": {"kind": "land-water", "requested_kind": "land-water",
                               "confirmed": True, "sea_level": 0.5, "operations": []}}
    if guides:
        body["guides"] = guides
    if drawn:
        body["drawn"] = {"width": 240, "height": 120, "strokes": 3, "tools": ["land"],
                         "land_share": 0.2, "rivers": [], "labels": [], "realms": [],
                         "cities": [{"name": "Westhold", "kind": "town", "realm": "",
                                     "lat": 10.0, "lon": -60.0}],
                         "roads": [], "sea_lanes": []}
    return body


@pytest.fixture(scope="module")
def mask_terrain(tmp_path_factory):
    return _terrain_upload(_upload(), str(tmp_path_factory.mktemp("mask")))


def _ground(terrain, seed):
    """A small card's land and heights, drawn by the build's own first steps."""
    return _ground_at(terrain, seed, 120, 60)


# ---------------------------------------------------------------------------
# What varies and what is fixed, per input combination
# ---------------------------------------------------------------------------

def test_a_coastline_mask_keeps_its_land_on_every_card_and_varies_the_relief(mask_terrain):
    first, one = _ground(mask_terrain, 11)
    second, two = _ground(mask_terrain, 22)
    np.testing.assert_array_equal(one["land"], two["land"])
    agreement = ic.relief_agreement(first["signature"], second["signature"])
    assert agreement < ic.FREE_RELIEF, agreement
    planned = ic.plan(INPUTS, mask_terrain, first, second)
    assert planned["variety"] == "full"
    assert planned["recommended_count"] == ic.DEFAULT_COUNT == 12
    assert [row["id"] for row in planned["fixed"]] == ["coastline"]
    assert [row["id"] for row in planned["varies"]] == ["relief", "rivers", "plates", "story"]
    assert planned["varies"][-1]["shown"] is False


def test_a_plate_guide_holds_the_plates_and_still_varies_the_relief(tmp_path):
    terrain = _terrain_upload(_upload(plates=True), str(tmp_path))
    first, one = _ground(terrain, 11)
    second, two = _ground(terrain, 22)
    np.testing.assert_array_equal(one["land"], two["land"])
    planned = ic.plan(INPUTS, terrain, first, second)
    ids = [row["id"] for row in planned["fixed"]]
    assert ids == ["coastline", "plates"]
    assert "plates" not in [row["id"] for row in planned["varies"]]
    assert planned["variety"] in ("full", "limited")


def test_a_heightmap_and_plate_guide_leave_little_to_vary(tmp_path):
    terrain = _terrain_upload(_upload(plates=True, heights=True), str(tmp_path))
    first, one = _ground(terrain, 11)
    second, two = _ground(terrain, 22)
    np.testing.assert_array_equal(one["land"], two["land"])
    np.testing.assert_allclose(one["elevation"][one["land"]], two["elevation"][two["land"]])
    planned = ic.plan(INPUTS, terrain, first, second)
    assert planned["variety"] == "none" and planned["recommended_count"] == 0
    assert [row["id"] for row in planned["fixed"]] == ["coastline", "heights", "plates"]
    assert [row["id"] for row in planned["varies"]] == ["story"]
    # The search says so after two seeds and draws no cards.
    result = ic.search(INPUTS, terrain, count=6, search_seed=5)
    assert result["plan"]["variety"] == "none"
    assert result["results"] == [] and result["completed"] == 2


def test_a_regional_heightmap_keeps_its_ground_and_varies_only_its_surroundings(tmp_path):
    """Placed on a world it does not cover, a map with its own heights keeps
    them on every card, and the generated land around it still changes."""
    body = _upload(heights=True)
    body["interpretation"].update(complete_world=True, coverage_fraction=0.4)
    terrain = _terrain_upload(body, str(tmp_path))
    assert terrain["preparation"]["report"]["world_completion"]["enabled"]
    first, _ = _ground(terrain, 11)
    second, _ = _ground(terrain, 22)
    assert ic.relief_agreement(first["sheet_signature"], second["sheet_signature"]) >= ic.SAME_RELIEF
    planned = ic.plan(INPUTS, terrain, first, second)
    assert planned["variety"] == "limited" and planned["recommended_count"] == ic.LIMITED_COUNT
    assert [row["id"] for row in planned["fixed"]] == ["coastline", "heights"]
    assert [row["id"] for row in planned["varies"]] == ["surroundings", "plates", "story"]


def test_drawn_places_are_kept_and_named_as_the_authors(tmp_path):
    terrain = _terrain_upload(_upload(drawn=True), str(tmp_path))
    first, _ = _ground(terrain, 11)
    second, _ = _ground(terrain, 22)
    planned = ic.plan(INPUTS, terrain, first, second)
    ids = [row["id"] for row in planned["fixed"]]
    assert ids[0] == "coastline" and planned["fixed"][0]["label"] == "The land you drew"
    assert "places" in ids


# ---------------------------------------------------------------------------
# The search: a shortlist of different worlds, stamped with their inputs
# ---------------------------------------------------------------------------

def test_the_search_keeps_the_most_different_cards_of_its_seed_stream(mask_terrain):
    result = ic.search(INPUTS, mask_terrain, count=6, search_seed=5)
    cards = result["results"]
    assert len(cards) == 6 and result["completed"] == 12
    seeds = [card["seed"] for card in cards]
    assert len(set(seeds)) == 6 and set(seeds) <= set(ic.seed_stream(5, 12))
    stamp = ic.inputs_hash(INPUTS, mask_terrain)
    for card in cards:
        assert card["inputs_hash"] == stamp and card["search_seed"] == 5
        assert card["variation_kind"] == "import"
        assert card["thumbnail"].startswith("data:image/jpeg;base64,")
        assert card["preview"]["resolution"] == [ic.CARD_WIDTH, ic.CARD_HEIGHT]
        assert {check["id"] for check in card["contract"]["checks"]} == {
            "import:relief_agreement", "import:high_ground_inland_km"}
        # No raw signature on the wire.
        assert "signature" not in card
    # The same request gives the same shortlist.
    assert [card["seed"] for card in ic.search(INPUTS, mask_terrain, count=6,
                                               search_seed=5)["results"]] == seeds


def test_the_inputs_hash_names_the_map_and_the_inputs(mask_terrain, tmp_path):
    again = _terrain_upload(_upload(), str(tmp_path))
    assert ic.inputs_hash(INPUTS, mask_terrain) == ic.inputs_hash(INPUTS, again)
    other = _terrain_upload(_upload(plates=True), str(tmp_path))
    assert ic.inputs_hash(INPUTS, other) != ic.inputs_hash(INPUTS, mask_terrain)
    changed = {**INPUTS, "overrides": {"terrain_land_max_m": 5000.0}}
    assert ic.inputs_hash(changed, mask_terrain) != ic.inputs_hash(INPUTS, mask_terrain)


def test_a_cancelled_search_stops_between_seeds(mask_terrain):
    drawn = []

    def cancelled():
        return len(drawn) >= 3

    def progress(report):
        drawn.append(report["completed"])

    with pytest.raises(InterruptedError):
        ic.search(INPUTS, mask_terrain, count=12, search_seed=99,
                  on_progress=progress, cancelled=cancelled)
    assert len(drawn) == 3


def test_the_route_refuses_a_count_it_does_not_offer_and_runs_behind_the_gate(tmp_path):
    from studio_routes.actions import post_import_candidates
    context = {"worlds_root": lambda: str(tmp_path)}
    refused = post_import_candidates({"terrain_import": _upload(), "count": 7}, {}, context)
    assert refused.status == 400
    unconfirmed = _upload()
    unconfirmed["interpretation"]["confirmed"] = False
    assert post_import_candidates({"terrain_import": unconfirmed}, {}, context).status == 400
    answer = post_import_candidates({"terrain_import": _upload(), "plan_only": True,
                                     "count": 6, "search_seed": 3}, {}, context)
    assert answer.status == 200
    body = json.loads(answer.body) if isinstance(answer.body, (bytes, str)) else answer.body
    assert body["plan"]["variety"] == "full" and body["results"] == []


# ---------------------------------------------------------------------------
# The promise: the build of a chosen card is that card's world
# ---------------------------------------------------------------------------

def test_the_generate_route_keeps_an_import_cards_promise(mask_terrain, tmp_path):
    from studio_routes import jobs
    from world.candidate_promise import PROMISE_FILE
    card = ic.search(INPUTS, mask_terrain, count=6, search_seed=5)["results"][2]
    worlds = []

    def launch(_context, job):
        with patch.object(jobs.job_runners, "run_generation"):
            job.runner(None)
        worlds.append(tmp_path / job.world_id)
        return jobs.JsonResponse({"world_id": job.world_id}, 200)

    candidate = {**card, "resolution": card["preview"]["resolution"]}
    with patch.object(jobs, "_launch", side_effect=launch):
        for body in ({"seed": card["seed"], "candidate": candidate},
                     {"seed": card["seed"]},
                     {"seed": card["seed"] + 1, "candidate": candidate}):
            response = jobs.post_generate({"atlas": False, "tier": "sketch", **INPUTS,
                                           "terrain_import": _upload(), **body},
                                          {"worlds_root": lambda: str(tmp_path)})
            assert response.status == 200
    record = json.loads((worlds[0] / PROMISE_FILE).read_text())
    assert record["kind"] == "import" and record["seed"] == card["seed"]
    assert record["inputs_match"] is True
    assert record["inputs_hash"] == record["build_inputs_hash"] == card["inputs_hash"]
    # Measured again by the server from the build's own request.
    assert record["traits"] == card["traits"]
    assert len(record["signature"]) == ic.SIGNATURE_HEIGHT
    # Built without the step, or as another seed: no promise at all.
    assert not (worlds[1] / PROMISE_FILE).exists()
    assert not (worlds[2] / PROMISE_FILE).exists()


def test_a_saved_world_answers_its_cards_promises(mask_terrain, tmp_path):
    """The saved ground, averaged onto the card's grid, is measured as the card
    was: its own card's relief agrees, another card's does not."""
    import dataclasses
    from world.config import CONFIG
    from world.candidate_promise import promise_report
    cards = ic.search(INPUTS, mask_terrain, count=6, search_seed=5)["results"]
    chosen, other = cards[0], cards[1]
    _card, ground = _ground_at(mask_terrain, chosen["seed"], 480, 240)
    folder = tmp_path / "world"
    folder.mkdir()
    np.savez_compressed(folder / "world_data.npz", elevation=ground["elevation"].astype(np.float32),
                        land=ground["land"])
    config = {field.name: getattr(CONFIG, field.name) for field in dataclasses.fields(CONFIG)}
    (folder / "world_config.json").write_text(json.dumps(config, default=list))
    for card, holds in ((chosen, True), (other, False)):
        record = {"seed": card["seed"], "inputs_match": True,
                  **ic.promise_extra(INPUTS, mask_terrain, card)}
        checks = ic.saved_checks(str(folder), record)
        agreement = next(check for check in checks if check["metric"] == "relief_agreement")
        assert agreement["passed"] is holds, agreement
        report = promise_report(record, checks)
        if holds:
            assert report["held"] == report["promised"] == 2
    assert ic.saved_checks(str(folder), {"seed": 1}) is None


def _ground_at(terrain, seed, width, height):
    """A card at this size, with the land and heights the import gave it."""
    captured = {}
    from world import terrain_import
    original = terrain_import.import_heightfield

    def spy(cfg, grid, reference_elevation=None):
        result = original(cfg, grid, reference_elevation=reference_elevation)
        captured["land"] = result.land.copy()
        captured["elevation"] = np.asarray(result.elevation).copy()
        return result

    with patch.object(terrain_import, "import_heightfield", spy):
        card = ic.draw_card(INPUTS, terrain, seed, width=width, height=height,
                            include_image=False)
    return card, captured
