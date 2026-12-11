"""The game master's session sheet (world/session_sheet.py)."""
import datetime
import io
import itertools

import pytest
from pypdf import PdfReader

from world import campaign as campaigns, campaign_today, roll_tables, session_sheet


@pytest.fixture
def world(tmp_path, monkeypatch):
    folder = str(tmp_path)
    campaigns.update_campaigns(folder, {"action": "create", "name": "The Ashen Road"})

    def act(**command):
        data = campaigns.update_campaigns(folder, command)
        return next(row for row in data["campaigns"] if row["id"] == data["active_id"])

    act(action="save_token", token={"name": "The Company", "kind": "party", "lat": 10, "lon": 20, "supplies_days": 2})
    act(action="save_token", token={"name": "Mule train", "lat": 10, "lon": 21, "supplies_days": 9, "water_days": 6})
    session = act(action="start_session", title="Into the marsh")["sessions"][0]
    act(action="save_session", session={**session, "strong_start": "Bog lights circle the camp", "secrets": [
        {"text": "The ferryman is the abbot's son", "found": True}, {"text": "The bell rings under water"}]})
    board = campaigns.load_campaigns(folder)["campaigns"][0]["board"]
    lane = board["lanes"][0]["id"]
    board["cards"] = [
        {"lane": lane, "title": "The Drowned Choir wakes", "clock": {"segments": 6, "filled": 2, "session_end": True}},
        {"lane": lane, "title": "The toll is paid", "clock": {"segments": 4, "filled": 4}},
        {"lane": lane, "title": "A plain note"}]
    act(action="save_board", board=board, revision=campaigns.load_campaigns(folder)["campaigns"][0]["board_revision"])
    # The day and its weather are campaign_today's; the tables roll_tables'.
    monkeypatch.setattr(campaign_today, "today", lambda _dir, _id, _days: {
        "date": {"text": "12 Hearthmoon"}, "clock_label": "Day 1", "festivals": ["Lantern Night"],
        "festivals_ahead": [], "place": {"name": "The Company", "lat": 10, "lon": 20},
        "weather": {"sky": "overcast", "water": "light rain", "temperature_c": 7.5, "wind": "a stiff breeze",
                    "wind_from": "west", "storms": []},
        "outlook_summary": {"low_c": 3.0, "high_c": 9.0, "wet_days": 2, "storm_days": 0}})
    tables = {"rumours": {"title": "Marsh rumours", "scope": {"name": "Westmark"},
                          "entries": [{"text": f"Rumour {n}", "weight": 1} for n in range(5)]}}
    monkeypatch.setattr(roll_tables, "table_at", lambda _dir, kind, _lat, _lon: tables.get(kind))
    return folder


def test_the_sheet_gathers_the_day_the_supplies_the_clocks_the_session_and_three_rolls(world):
    counter = itertools.count()
    sheet = session_sheet.build(world, today=datetime.date(2026, 11, 11), randbelow=lambda n: next(counter) % n)
    assert sheet["date"] == "12 Hearthmoon" and sheet["printed_on"] == "2026-11-11"
    assert [(row["name"], row["days"]) for row in sheet["supplies"]] == [("The Company", 2.0), ("Mule train", 9.0)]
    # Only the clocks still running.
    assert [row["title"] for row in sheet["clocks"]] == ["The Drowned Choir wakes"]
    assert sheet["session"]["strong_start"] == "Bog lights circle the camp"
    rumours = sheet["rolled"]["rumours"]
    assert rumours["table"] == "Marsh rumours" and len(set(rumours["results"])) == 3
    assert sheet["rolled"]["encounters"] is None
    text = session_sheet.markdown(sheet)
    assert "# The Ashen Road · Session 1: Into the marsh" in text
    assert "overcast, light rain, 7.5 °C" in text and "Lantern Night" in text
    assert "The Company: 2 days of rations (running low)" in text
    assert "Mule train: 9 days of rations, 6 days of water\n" in text
    assert "The Drowned Choir wakes: ●●○○○○ 2/6 · moves at the session's end" in text
    assert "☐ The bell rings under water" in text and "abbot's son" not in text
    assert "- Make a roll table of encounters to roll for where the party stands." in text
    # One printed page.
    reader = PdfReader(io.BytesIO(session_sheet.pdf(sheet)))
    assert len(reader.pages) == 1
    assert "Bog lights circle the camp" in reader.pages[0].extract_text()


def test_a_busy_session_still_prints_on_one_page():
    """Many secrets and clocks set the type smaller rather than spill a few
    lines onto a second page; past a readable size it breaks cleanly."""
    from world.print_text import FIT_SCALES, fitted, layout, markdown_pdf
    busy = "# A busy night\n\n## Secrets\n\n" + "\n".join(
        f"- ☐ Secret number {n}: the abbot's son knows where the bell lies" for n in range(58))
    assert len(layout(busy)) == 2
    laid = fitted(busy)
    assert len(laid) == 1 and laid[0][0][3] < 16
    assert PdfReader(io.BytesIO(markdown_pdf(busy, fit_pages=1))).pages.__len__() == 1
    huge = "# Too much\n\n" + "\n".join(f"- line {n}" for n in range(400))
    pages = fitted(huge)
    assert len(pages) > 1 and pages[0][0][3] == round(16 * FIT_SCALES[-1], 2)


def test_the_route_prints_the_sheet(world, tmp_path):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    import os
    import shutil
    folder = tmp_path / "worlds" / "world_table"
    folder.mkdir(parents=True)
    shutil.copy(os.path.join(world, campaigns.CAMPAIGN_FILE), folder / campaigns.CAMPAIGN_FILE)
    answer = dispatch_world_export_route("/api/worlds/world_table/export/session-sheet", query={},
                                         worlds_root=str(tmp_path / "worlds"))
    assert isinstance(answer, FileResponse) and answer.download_name == "world_table_session_sheet.pdf"
    markdown = dispatch_world_export_route("/api/worlds/world_table/export/session-sheet",
                                           query={"format": ["md"]}, worlds_root=str(tmp_path / "worlds"))
    with open(markdown.path, encoding="utf-8") as stream:
        assert "## Strong start" in stream.read()
    refused = dispatch_world_export_route("/api/worlds/world_table/export/session-sheet",
                                          query={"format": ["docx"]}, worlds_root=str(tmp_path / "worlds"))
    assert isinstance(refused, JsonResponse) and refused.status == 400


def test_a_secret_about_a_board_card_names_it_while_the_board_holds_it(world):
    data = campaigns.load_campaigns(world)
    current = data["campaigns"][0]
    card = next(row for row in current["board"]["cards"] if row["title"] == "A plain note")
    session = current["sessions"][-1]
    secrets = [{**row, "card_id": card["id"]} if row["text"] == "The bell rings under water" else {**row, "card_id": "gone"}
               for row in session["secrets"]]
    data = campaigns.update_campaigns(world, {"action": "save_session", "session": {**session, "secrets": secrets}})
    saved = data["campaigns"][0]["sessions"][-1]["secrets"]
    # A card the board does not hold is dropped, not kept dangling.
    assert [row["card_id"] for row in saved] == ["", card["id"]]
    sheet = session_sheet.build(world, today=datetime.date(2026, 11, 11), randbelow=lambda n: 0)
    assert sheet["session"]["secrets"][1]["card"] == "A plain note"
    assert "- ☐ The bell rings under water *(about A plain note)*" in session_sheet.markdown(sheet)


def test_the_sheet_opens_with_last_time_as_end_session_wrote_it(world):
    campaigns.update_campaigns(world, {"action": "end_session", "summary": "They crossed the marsh.",
                                       "rewards": "40 gold", "hooks": "Who rang the bell?"})
    campaigns.update_campaigns(world, {"action": "start_session", "title": "The drowned abbey"})
    sheet = session_sheet.build(world, today=datetime.date(2026, 11, 11), randbelow=lambda n: 0)
    assert sheet["last_time"] == {"number": 1, "title": "Into the marsh", "summary": "They crossed the marsh.",
                                  "rewards": "40 gold", "hooks": "Who rang the bell?"}
    text = session_sheet.markdown(sheet)
    assert "## Last time: session 1, Into the marsh" in text
    assert "- Rewards: 40 gold" in text and "- Threads to pick up: Who rang the bell?" in text
    assert text.index("## Last time") < text.index("## Strong start")


def test_the_sheet_and_the_today_card_read_the_same_week(world, monkeypatch):
    week = [{"date": f"Day {n}", "in_days": n, "temperature_c": 20.0 + n,
             "sky": "overcast", "water": "rain" if n % 2 else "dry",
             "wind": "a light breeze", "wind_from": "west", "storms": []}
            for n in range(1, campaign_today.DEFAULT_OUTLOOK_DAYS + 1)]
    calls = []

    def card(_dir, _id, days):
        calls.append(days)
        return {
            "date": {"text": "12 Hearthmoon"}, "clock_label": "Day 1", "festivals": [],
            "festivals_ahead": [], "place": {"name": "The Company"},
            "weather": {"sky": "overcast", "water": "light rain", "temperature_c": 19.0,
                        "wind": "a light breeze", "wind_from": "west", "storms": []},
            "outlook": week[:days],
            "outlook_summary": {"low_c": 21.0, "high_c": 27.0, "wet_days": 3, "storm_days": 0},
        }

    monkeypatch.setattr(campaign_today, "today", card)
    today = campaign_today.today(world, "campaign", campaign_today.DEFAULT_OUTLOOK_DAYS)
    sheet = session_sheet.build(world, today=datetime.date(2026, 11, 11), randbelow=lambda n: 0)
    assert calls == [campaign_today.DEFAULT_OUTLOOK_DAYS] * 2
    assert sheet["outlook"] == today["outlook"]
    assert sheet["outlook_summary"] == today["outlook_summary"]
    assert sheet["outlook_summary"]["low_c"] < sheet["outlook_summary"]["high_c"]
    assert f"Next days: 21 to 27 °C, 3 wet" in session_sheet.markdown(sheet)
