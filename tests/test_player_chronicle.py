"""The player-facing Chronicle booklet (world/player_chronicle.py)."""
from __future__ import annotations

import io
import json
from pathlib import Path

from pypdf import PdfReader

from world import player_chronicle


def _world(tmp_path: Path) -> str:
    data = {"eras": [{
        "id": "era_ash", "title": "The Age of Ash", "year_label": "Year 1–50",
        "start_year": 1, "end_year": 51, "summary": "Two realms rose around the river.",
        "order": 0, "events": [
            {"id": "war", "type": "war", "title": "The Vale rises",
             "description": "The Kingdom of Vale takes the river crossing.",
             "year": 10, "participants": ["Kingdom of Vale"]},
            {"id": "plague", "type": "disaster", "title": "The Grey Fever",
             "description": "A plague closes the lower market.", "year": 20},
            {"id": "secret", "type": "politics", "title": "The hidden pact",
             "description": "The queen poisons the heir.", "year": 30, "hidden": True},
        ]},
    ], "active_era_id": "era_ash"}
    (tmp_path / "historical_map.json").write_text(json.dumps(data), encoding="utf-8")
    return str(tmp_path)


def test_the_booklet_has_eras_realms_wars_plagues_and_famines(tmp_path):
    book = player_chronicle.contents(_world(tmp_path))
    text = player_chronicle.markdown(book)
    assert "The Age of Ash" in text and "Two realms rose around the river." in text
    assert "The Vale rises" in text and "Kingdom of Vale" in text
    assert "The Grey Fever" in text
    assert "The hidden pact" not in text and "poisons" not in text


def test_the_booklet_leaves_out_gm_only_events_and_secret_blocks(tmp_path):
    world = _world(tmp_path)
    data = json.loads((Path(world) / "historical_map.json").read_text())
    data["eras"][0]["events"].append({
        "id": "gm", "type": "war", "title": "The GM's private war",
        "description": "Only the GM knows.", "year": 40, "gm_only": True})
    data["eras"][0]["events"].append({
        "id": "secret-block", "type": "disaster", "title": "The public tremor",
        "description": "The ground shakes.\n\n> [!secret] The cause\n> is a dragon.", "year": 41})
    (Path(world) / "historical_map.json").write_text(json.dumps(data))
    text = player_chronicle.markdown(player_chronicle.contents(world))
    assert "private war" not in text and "Only the GM" not in text
    assert "The public tremor" in text and "dragon" not in text


def test_blank_player_title_never_copies_the_gm_profile_name(tmp_path, monkeypatch):
    profile = {"id": "c1", "name": "GM secret destination", "player_title": ""}
    monkeypatch.setattr(player_chronicle, "_campaign", lambda *args: profile)
    book = player_chronicle.contents(_world(tmp_path), "c1")
    assert "GM secret destination" not in player_chronicle.markdown(book)
    assert book["campaign_name"] == ""


def test_a_campaign_hides_its_unrevealed_play_events():
    campaign = {"id": "campaign_1", "battles": [{"id": "b1", "player_visible": False}],
                "living": {"revealed": []}}
    hidden = {"source_event_id": "play:campaign_1:battle:b1"}
    visible = {"source_event_id": "play:campaign_1:news:n1"}
    campaign["living"]["revealed"] = [{"id": "n1"}]
    assert player_chronicle._play_visible(hidden, campaign) is False
    assert player_chronicle._play_visible(visible, campaign) is True
    assert player_chronicle._play_visible(visible, None) is False


def test_the_booklet_prints_as_a_pdf(tmp_path):
    data = player_chronicle.pdf(_world(tmp_path))
    assert data.startswith(b"%PDF")
    assert PdfReader(io.BytesIO(data)).pages


def test_the_export_route_prints_the_booklet(tmp_path):
    from studio_routes.parsers import FileResponse
    from studio_routes.world_exports import dispatch_world_export_route
    root = tmp_path / "worlds"
    world = root / "world_one"
    world.mkdir(parents=True)
    (world / "historical_map.json").write_text(
        (Path(_world(tmp_path)) / "historical_map.json").read_text(), encoding="utf-8")
    answer = dispatch_world_export_route(
        "/api/worlds/world_one/export/player-chronicle", query={"format": ["md"]},
        worlds_root=str(root))
    assert isinstance(answer, FileResponse)
    assert answer.download_name == "world_one_player_chronicle.md"
    with open(answer.path, encoding="utf-8") as stream:
        assert "The Age of Ash" in stream.read()


def _engine_world(tmp_path: Path) -> str:
    """A Living History era as the engine writes it (world/living_history.py)."""
    from world import history_events as ev
    from world.living_history import LIVING_ERA_PREFIX, untold_era_summary
    war = ev.make_event(year=120, kind="conquest", title="Vale takes Ashford", subject="1-2",
                        participants=["Vale", "Ashford"], causes=[
                            ev.cause("Division", "Ashford was divided (stability 0.45, after the lost war).", "stability"),
                            ev.cause("Treasuries", "Vale's treasury held 1.6 years of revenue; Ashford's was empty.",
                                     "treasury in years of revenue"),
                            ev.cause("Route", "The army marched up the river road.", "roads")],
                        consequence="Ashford became part of Vale. Stability fell to 0.31.")
    famine = ev.make_event(year=150, kind="famine", title="The Hunger of 150", subject="3",
                           consequence="Stability held at 0.62: hunger that kills under 5% of a realm's people "
                                       "does not shake it.")
    data = {"eras": [
        {"id": f"{LIVING_ERA_PREFIX}100", "title": "The Rise of Vale", "year_label": "100–199",
         "summary": "Vale won 12,000 km² in 2 wars. The Grey Fever (130–132): Stability fell to 0.40.",
         "order": 0, "events": [{"id": "lh_w", "type": "war", "title": war["title"],
                                 "description": ev.describe(war), "year": 120},
                                {"id": "lh_f", "type": "disaster", "title": famine["title"],
                                 "description": ev.describe(famine), "year": 150}]},
        {"id": f"{LIVING_ERA_PREFIX}200", "title": "Quiet years", "year_label": "200–299",
         "summary": untold_era_summary("steady", 1), "order": 1,
         "events": [{"id": "lh_q", "type": "politics", "title": "A quiet crowning", "year": 210,
                     "description": "The council chose a new king."}]},
    ], "active_era_id": f"{LIVING_ERA_PREFIX}100"}
    (tmp_path / "historical_map.json").write_text(json.dumps(data), encoding="utf-8")
    return str(tmp_path)


ENGINE_WORKING = ("0.45", "0.31", "0.62", "0.40", "years of revenue", "stability", "Stability",
                  "Generated by Living History", "km²", "5%", "river road", "Cause:", "Consequence:")


def test_the_booklet_tells_living_history_in_plain_prose(tmp_path):
    """QA116S round 7: no "stability 0.45", treasuries or "Generated by Living History" for players."""
    text = player_chronicle.markdown(player_chronicle.contents(_engine_world(tmp_path)))
    for working in ENGINE_WORKING:
        assert working not in text, working
    assert "Vale takes Ashford" in text and "Ashford became part of Vale." in text
    assert "The Hunger of 150" in text and "Quiet years" in text
    assert "The council chose a new king." in text


def test_the_reader_companion_timeline_reads_the_same_plain_prose(tmp_path):
    from world.reader_packet import _timeline
    world = _engine_world(tmp_path)
    data = json.loads((tmp_path / "historical_map.json").read_text())
    data["eras"][1]["events"].append({"id": "gm", "type": "war", "title": "The GM's private war",
                                      "description": "Only the GM knows.", "year": 220, "gm_only": True})
    (tmp_path / "historical_map.json").write_text(json.dumps(data))
    text = "\n".join(_timeline(world))
    for working in ENGINE_WORKING:
        assert working not in text, working
    assert "Ashford became part of Vale." in text and "private war" not in text
